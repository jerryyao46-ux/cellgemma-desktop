"""Bounded, non-executing expression import for CellGemma baselines.

CSV/TSV: genes x cells with a header and a gene-symbol first column.
H5AD: cells x genes, read backed and reduced in bounded sparse/dense blocks.
The returned values are log1p expression, never observed perturbation results.
"""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Any

import numpy as np

MAX_FILE_BYTES = 4 * 1024**3
MAX_GENES = 200_000
MAX_CELLS = 2_000_000
MAX_CSV_COLUMNS = 10_000
MAX_MATRIX_ELEMENTS = 2_000_000_000
MAX_DENSE_ELEMENTS = 50_000_000
MAX_SPARSE_NNZ = 50_000_000
MAX_AUX_BYTES = 128 * 1024**2
BLOCK_ELEMENTS = 1_000_000
PREVIEW_GENES = 20
_GENE = re.compile(r"[A-Z0-9][A-Z0-9_.-]{0,63}\Z")
_ENSEMBL = re.compile(r"ENS[A-Z]*G[0-9]+(?:\.[0-9]+)?\Z")
_GENE_HEADERS = {"gene", "genes", "gene_symbol", "gene_symbols", "symbol", "symbols"}
_BIOTYPE_COLUMNS = ("gene_biotype", "gene_type", "feature_biotype", "biotype")


class ExpressionImportError(ValueError):
    """An input violates the documented expression format or resource limits."""


def _fail(message: str) -> None:
    raise ExpressionImportError(message)


def _gene_name(value: Any, row: int) -> str:
    if value is None:
        _fail(f"第 {row} 个基因名称为空；请提供 HGNC gene symbol。")
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="strict")
    text = str(value).strip().upper()
    if not text or text in {"NAN", "NONE", "NULL", "<NA>"}:
        _fail(f"第 {row} 个基因名称为空；请提供 HGNC gene symbol。")
    if not _GENE.fullmatch(text) or not re.search(r"[A-Z]", text):
        _fail(f"第 {row} 个基因名称格式错误：{text[:70]!r}；请使用 HGNC gene symbol。")
    return text


def _validate_values(values: np.ndarray, location: str) -> None:
    if values.dtype.kind not in "iuf":
        _fail(f"{location} 必须为实数表达值。")
    if not np.isfinite(values).all():
        _fail(f"{location} 含 NaN/Inf；表达值必须全部为有限数。")
    if (values < 0).any():
        _fail(f"{location} 含负值；请导入非负 counts 或 log1p 表达，勿使用 scaled/z-score 矩阵。")


def _check_shape(cells: int, genes: int, *, dense: bool) -> None:
    if cells <= 0 or genes <= 0:
        _fail("表达矩阵为空；至少需要一个细胞和一个基因。")
    if cells > MAX_CELLS or genes > MAX_GENES:
        _fail(f"矩阵超过导入上限：细胞 ≤ {MAX_CELLS:,}，基因 ≤ {MAX_GENES:,}。")
    limit = MAX_DENSE_ELEMENTS if dense else MAX_MATRIX_ELEMENTS
    if cells * genes > limit:
        _fail(f"矩阵超过{'稠密' if dense else '逻辑'}元素上限 {limit:,}；请先筛选或分组导出。")


def _read_delimited(path: Path) -> tuple[list[str], np.ndarray, int, list[str]]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    genes: list[str] = []
    means: list[float] = []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, delimiter=delimiter, strict=True)
        try:
            header = next(rows)
        except StopIteration:
            _fail("文件为空；请提供含 gene,expression 表头的 CSV 或 TSV。")
        if len(header) < 2 or header[0].strip().lower() not in _GENE_HEADERS:
            _fail("CSV/TSV 必须有表头，首列为 gene/gene_symbol，后续列为 expression 或各细胞表达。")
        cells = len(header) - 1
        if cells > MAX_CSV_COLUMNS:
            _fail(f"CSV/TSV 细胞列数超过 {MAX_CSV_COLUMNS:,}；请使用 H5AD 或先做 pseudobulk。")
        names = [name.strip() for name in header[1:]]
        if any(not name for name in names) or len(set(names)) != len(names):
            _fail("表达列名称必须非空且唯一。")
        for line, row in enumerate(rows, start=2):
            if len(row) != len(header):
                _fail(f"第 {line} 行列数为 {len(row)}，表头要求 {len(header)} 列。")
            _check_shape(cells, len(genes) + 1, dense=True)
            gene = _gene_name(row[0], line)
            try:
                values = np.asarray(row[1:], dtype=np.float64)
            except (ValueError, OverflowError):
                _fail(f"第 {line} 行含非数字或空表达值。")
            _validate_values(values, f"第 {line} 行")
            # Divide first to avoid an otherwise unnecessary overflowing sum.
            mean = float(np.sum(values / cells, dtype=np.float64))
            if not math.isfinite(mean):
                _fail(f"第 {line} 行表达值过大，均值溢出。")
            genes.append(gene)
            means.append(mean)
    if not genes:
        _fail("文件只有表头，没有基因数据。")
    return genes, np.asarray(means), cells, ["CSV/TSV 未含 protein-coding 注释：保留全部基因；未自动推断蛋白编码集合。"]


def _h5_matrix_shape(node: Any) -> tuple[tuple[int, int], bool]:
    import h5py

    if isinstance(node, h5py.Dataset):
        shape = node.shape
        dense = True
        if node.dtype.kind not in "iuf":
            _fail("H5AD 表达矩阵必须为实数类型。")
    else:
        encoding = node.attrs.get("encoding-type", "")
        if isinstance(encoding, bytes):
            encoding = encoding.decode()
        if encoding not in {"csr_matrix", "csc_matrix"}:
            _fail(f"不支持此 H5AD 矩阵编码：{encoding!r}。")
        shape = node.attrs.get("shape", ())
        dense = False
        if "data" not in node or node["data"].dtype.kind not in "iuf":
            _fail("H5AD 稀疏表达矩阵缺少实数 data。")
        if node["data"].size > MAX_SPARSE_NNZ:
            _fail(f"H5AD 稀疏非零元素超过 {MAX_SPARSE_NNZ:,}；请先筛选或分组导出。")
    if len(shape) != 2:
        _fail("H5AD 表达矩阵必须为二维 cells × genes。")
    shape = (int(shape[0]), int(shape[1]))
    _check_shape(*shape, dense=dense)
    return shape, dense


def _h5_preflight(path: Path, scale: str) -> str:
    """Bound eagerly loaded auxiliary H5AD datasets before anndata opens them.

    anndata backed mode backs X/raw.X, not layers, obs, uns or obsm. Counting
    uncompressed bytes avoids accepting a compressed multi-GB layer as tiny.
    """
    import h5py

    with h5py.File(path, "r") as file:
        auxiliary_bytes = 0
        seen: set[int] = set()

        def visit(group: Any, prefix: str = "") -> None:
            nonlocal auxiliary_bytes
            address = int(h5py.h5o.get_info(group.id).addr)
            if address in seen:
                _fail("H5AD 含循环/共享硬链接；请用 AnnData 重新导出标准文件。")
            seen.add(address)
            for key in group:
                name = f"{prefix}/{key}" if prefix else key
                link = group.get(key, getlink=True)
                if not isinstance(link, h5py.HardLink):
                    _fail("H5AD 含外部/软链接；请导出不引用其他文件的独立 H5AD。")
                node = group[key]
                if isinstance(node, h5py.Dataset):
                    if node.external is not None:
                        _fail("H5AD 含外置数据存储；请重新导出独立 H5AD。")
                    if node.is_virtual:
                        _fail("H5AD 含虚拟数据集；请重新导出独立 H5AD。")
                    if not (name == "X" or name.startswith("X/") or name == "raw/X" or name.startswith("raw/X/")):
                        auxiliary_bytes += int(node.size) * max(int(node.dtype.itemsize), 64 if node.dtype.kind == "O" else 1)
                        if auxiliary_bytes > MAX_AUX_BYTES:
                            _fail(f"H5AD 辅助层/元数据超过 {MAX_AUX_BYTES // 1024**2} MiB 的内存上限；backed 模式仍会加载 layers，请仅保留必要层或把 counts 保存为 X。")
                else:
                    visit(node, name)
        # Reject links before resolving X/layers/raw paths, so a source link
        # cannot cause a read from a separate file during shape validation.
        visit(file)
        if scale == "counts" and "layers/counts" in file:
            source = "layers/counts"
        elif scale == "counts" and "raw/X" in file:
            source = "raw/X"
        else:
            source = "X"
        if source not in file:
            _fail(f"H5AD 中缺少 {source} 表达矩阵。")
        _h5_matrix_shape(file[source])
    return source


def _read_h5ad(path: Path, scale: str) -> tuple[list[str], np.ndarray, int, list[str]]:
    try:
        import anndata as ad
        import pandas as pd
        from scipy import sparse
    except ImportError as exc:
        _fail(f"H5AD 导入需要 anndata、h5py、scipy、pandas：{exc}")
    source = _h5_preflight(path, scale)
    warnings: list[str] = []
    obj = None
    try:
        obj = ad.read_h5ad(path, backed="r")
        if source == "layers/counts":
            matrix, var = obj.layers["counts"], obj.var
        elif source == "raw/X":
            matrix, var = obj.raw.X, obj.raw.var
        else:
            matrix, var = obj.X, obj.var
        cells, width = map(int, matrix.shape)
        gene_values = var["gene_symbols"] if "gene_symbols" in var else var.index
        if any(pd.isna(value) for value in gene_values):
            _fail("H5AD 基因名称含缺失值；请补齐 var['gene_symbols']。")
        genes = [_gene_name(value, i + 1) for i, value in enumerate(gene_values)]
        warnings.append(f"H5AD 使用 {source.replace('/', '.')}，基因来自 " + ("var['gene_symbols']。" if "gene_symbols" in var else "var_names。"))
        if scale == "counts":
            warnings.append("counts 是用户声明的输入尺度；所选层未被自动证明为原始计数，请核对数据来源。")
        sums = np.zeros(width, dtype=np.float64)
        step = max(1, min(1024, BLOCK_ELEMENTS // max(1, width)))
        for first in range(0, cells, step):
            block = matrix[first:min(first + step, cells), :]
            if sparse.issparse(block):
                _validate_values(block.data, f"H5AD 第 {first + 1} 个细胞起的稀疏块")
                # Sparse values stay sparse; only the gene-sized reduction is dense.
                reduced = np.asarray((block.astype(np.float64) / cells).sum(axis=0)).reshape(-1)
            else:
                block = np.asarray(block)
                _validate_values(block, f"H5AD 第 {first + 1} 个细胞起的数据块")
                reduced = np.sum(block.astype(np.float64) / cells, axis=0, dtype=np.float64)
            sums += reduced
            if not np.isfinite(sums).all():
                _fail("H5AD 表达值过大，pseudobulk 均值溢出。")
        biotype = next((column for column in _BIOTYPE_COLUMNS if column in var), None)
        if biotype is None:
            warnings.append("H5AD 缺少 protein-coding biotype 注释：保留全部基因；未自动推断蛋白编码集合。")
        else:
            coding = np.asarray([str(value).strip().lower().replace("-", "_") == "protein_coding" for value in var[biotype]])
            if not coding.any():
                _fail(f"H5AD {biotype} 注释没有 protein_coding 基因；请核对物种/基因注释。")
            removed = int((~coding).sum())
            genes = [gene for gene, keep in zip(genes, coding) if keep]
            sums = sums[coding]
            warnings.append(f"按 var['{biotype}'] 保留 protein_coding 基因，移除 {removed} 个其他/未注释特征。")
        return genes, sums, cells, warnings
    finally:
        if obj is not None:
            obj.file.close()


def _finish(genes: list[str], values: np.ndarray, cells: int, scale: str,
            target_sum: float, warnings: list[str], name: str) -> dict[str, Any]:
    ensembl_count = sum(bool(_ENSEMBL.fullmatch(gene)) for gene in genes)
    if ensembl_count == len(genes):
        _fail("只有 Ensembl gene IDs；请先映射为人类 HGNC gene symbols，H5AD 可写入 var['gene_symbols']，再导入。")
    if ensembl_count:
        warnings.append(f"含 {ensembl_count} 个 Ensembl IDs，尚未转换为 HGNC symbols；请核对基因映射与模型覆盖率。")
    merged: dict[str, list[float]] = {}
    for gene, value in zip(genes, values):
        entry = merged.setdefault(gene, [0.0, 0])
        entry[0] += float(value)
        entry[1] += 1
    duplicates = len(genes) - len(merged)
    genes = list(merged)
    values = np.asarray([total if scale == "counts" else total / count for total, count in merged.values()], dtype=np.float64)
    _validate_values(values, "合并后的表达向量")
    if duplicates:
        warnings.append(f"合并 {duplicates} 个重复基因行：" + ("原始 counts 按基因求和。" if scale == "counts" else "预处理 log1p 表达按基因取均值。"))
    if not (values > 0).any():
        _fail("表达向量全为零；请提供含非零基因表达的对照数据。")
    if scale == "counts":
        # Scale first to preserve finite ratios for very large finite counts.
        scaled = values / float(values.max())
        values = np.log1p((scaled / float(scaled.sum())) * target_sum)
        warnings.append(f"raw counts 跨 {cells} 个细胞求 mean，再按保留基因归一化到 {target_sum:g} 并 log1p。target_sum 为用户参数，不保证等于训练数据集的中位文库大小。")
    else:
        warnings.append(f"输入声明为 log1p：跨 {cells} 个细胞取 log-space mean，未重复 library normalization/log1p；这与先聚合 raw counts 再变换不同。")
    warnings.append("基因仅规范为大写符号格式；未在线核对 HGNC 名称有效性、别名或物种。")
    result_values = [float(value) for value in values]
    return {"genes": genes, "values": result_values, "genes_count": len(genes),
            "cells_count": cells, "preview": [{"gene": gene, "value": value} for gene, value in zip(genes[:PREVIEW_GENES], result_values[:PREVIEW_GENES])],
            "warnings": warnings, "name": name,
            "input_scale": scale, "output_scale": "log1p",
            "normalization_target_sum": target_sum if scale == "counts" else None,
            "aggregation": "mean_counts_then_normalize_log1p" if scale == "counts" else "mean_log1p"}


def import_expression(path: str, scale: str = "log1p", target_sum: float = 10000.0) -> dict[str, Any]:
    """Import a user-selected baseline; output ``values`` always uses log1p scale.

    H5AD source selection: log1p -> X; counts -> layers['counts'], else raw.X,
    else X. Counts mode is the user's assertion of raw-count semantics. No
    inference, gene annotation downloads, pickle loading or executable code.
    Resource limits are module constants and produce explicit ValueErrors.
    Scientific provenance fields record the input/output scales, aggregation and
    the counts normalization target. For preprocessed log1p input the original
    normalization target is unknown, so normalization_target_sum is None.
    """
    if scale not in {"counts", "log1p"}:
        _fail("scale 必须为 'counts' 或 'log1p'。")
    if isinstance(target_sum, bool):
        _fail("target_sum 必须是有限正数。")
    try:
        target_sum = float(target_sum)
    except (TypeError, ValueError, OverflowError):
        _fail("target_sum 必须是有限正数。")
    if not math.isfinite(target_sum) or target_sum <= 0:
        _fail("target_sum 必须是有限正数。")
    if not isinstance(path, str) or not path.strip():
        _fail("请输入本地表达数据文件路径。")
    source = Path(path).expanduser()
    if not source.is_file():
        _fail("表达数据文件不存在或不是普通文件。")
    if source.suffix.lower() not in {".csv", ".tsv", ".h5ad"}:
        _fail("支持的表达数据格式为 .csv、.tsv、.h5ad。")
    if source.stat().st_size == 0:
        _fail("表达数据文件为空。")
    if source.stat().st_size > MAX_FILE_BYTES:
        _fail(f"文件超过 {MAX_FILE_BYTES // 1024**3} GiB 导入上限；请先筛选或分组导出。")
    try:
        if source.suffix.lower() == ".h5ad":
            genes, values, cells, warnings = _read_h5ad(source, scale)
        else:
            genes, values, cells, warnings = _read_delimited(source)
        return _finish(genes, values, cells, scale, target_sum, warnings, source.name)
    except ExpressionImportError:
        raise
    except (OSError, UnicodeError, csv.Error, ValueError, KeyError, TypeError, OverflowError) as exc:
        raise ExpressionImportError(f"表达数据解析失败：{exc}") from exc
