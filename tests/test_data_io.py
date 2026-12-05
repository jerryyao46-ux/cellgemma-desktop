from __future__ import annotations

import math

import numpy as np
import pytest

from cellgemma import data_io
from cellgemma.data_io import ExpressionImportError, import_expression


def csv_file(tmp_path, text, name="expression.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8-sig")
    return str(path)


def test_csv_log1p_single_profile(tmp_path):
    result = import_expression(csv_file(tmp_path, "gene,expression\nmyc,1.5\ntp53,2.5\n"))
    assert result["genes"] == ["MYC", "TP53"]
    assert result["values"] == [1.5, 2.5]
    assert result["genes_count"] == 2
    assert result["cells_count"] == 1
    assert result["preview"][0] == {"gene": "MYC", "value": 1.5}
    assert result["name"] == "expression.csv"
    assert result["input_scale"] == "log1p"
    assert result["output_scale"] == "log1p"
    assert result["normalization_target_sum"] is None
    assert result["aggregation"] == "mean_log1p"
    assert any("log-space mean" in warning for warning in result["warnings"])


def test_counts_mean_duplicates_then_normalize(tmp_path):
    path = csv_file(tmp_path, "gene,c1,c2\nmyc,2,4\nMYC,1,1\nTP53,2,2\n")
    result = import_expression(path, scale="counts", target_sum=12)
    assert result["genes"] == ["MYC", "TP53"]
    np.testing.assert_allclose(result["values"], np.log1p([8, 4]))
    assert result["cells_count"] == 2
    assert result["input_scale"] == "counts"
    assert result["output_scale"] == "log1p"
    assert result["normalization_target_sum"] == 12.0
    assert result["aggregation"] == "mean_counts_then_normalize_log1p"
    assert any("重复" in warning for warning in result["warnings"])
    assert any("未自动推断" in warning for warning in result["warnings"])


def test_tsv_log_mean_duplicate_average(tmp_path):
    path = csv_file(tmp_path, "gene\tc1\tc2\nMYC\t0\t2\nmyc\t2\t4\nTP53\t4\t6\n", "a.tsv")
    result = import_expression(path)
    assert result["values"] == [2, 5]


@pytest.mark.parametrize("target", [1543.0, 10000.0, 1000000.0])
def test_log1p_metadata_does_not_claim_unused_normalization_target(tmp_path, target):
    path = csv_file(tmp_path, "gene,expression\nMYC,2\nTP53,4\n")
    result = import_expression(path, scale="log1p", target_sum=target)
    assert result["values"] == [2.0, 4.0]
    assert result["normalization_target_sum"] is None
    assert result["input_scale"] == result["output_scale"] == "log1p"
    assert result["aggregation"] == "mean_log1p"
    assert result["warnings"]


@pytest.mark.parametrize("value", ["nan", "NaN", "inf", "-inf", "-0.01", "", "abc", "1+2j"])
def test_reject_invalid_expression(tmp_path, value):
    with pytest.raises(ExpressionImportError):
        import_expression(csv_file(tmp_path, f"gene,expression\nMYC,{value}\n"))


@pytest.mark.parametrize("gene", ["", " ", "NaN", "null", "123", "MY C", "<script>"])
def test_reject_invalid_gene(tmp_path, gene):
    with pytest.raises(ExpressionImportError):
        import_expression(csv_file(tmp_path, f"gene,expression\n{gene},1\n"))


def test_ensembl_only_rejected_with_action(tmp_path):
    path = csv_file(tmp_path, "gene,expression\nENSG00000141510.2,1\nENSG00000136997,2\n")
    with pytest.raises(ExpressionImportError, match="HGNC"):
        import_expression(path)


def test_mixed_ensembl_warns(tmp_path):
    result = import_expression(csv_file(tmp_path, "gene,expression\nENSG00000141510,1\nMYC,2\n"))
    assert any("Ensembl" in warning for warning in result["warnings"])


@pytest.mark.parametrize("text", ["", "gene,expression\n", "MYC,1\n", "gene,x,y\nMYC,1\n", "gene,x\nMYC,0\n", "gene,x,x\nMYC,1,2\n", "gene,\nMYC,1\n", "gene,x\n\n"])
def test_reject_empty_or_malformed_csv(tmp_path, text):
    with pytest.raises(ExpressionImportError):
        import_expression(csv_file(tmp_path, text))


@pytest.mark.parametrize("target", [float("nan"), float("inf"), 0, -1, True, "bad"])
def test_invalid_target_sum(tmp_path, target):
    with pytest.raises(ExpressionImportError, match="target_sum"):
        import_expression(csv_file(tmp_path, "gene,expression\nMYC,1\n"), target_sum=target)


def test_invalid_scale_path_extension(tmp_path):
    with pytest.raises(ExpressionImportError, match="scale"):
        import_expression("missing.csv", scale="zscore")
    with pytest.raises(ExpressionImportError, match="路径"):
        import_expression("")
    with pytest.raises(ExpressionImportError, match="不存在"):
        import_expression(str(tmp_path / "missing.csv"))
    with pytest.raises(ExpressionImportError, match="格式"):
        import_expression(csv_file(tmp_path, "stuff", "a.pkl"))


def test_limits_csv(tmp_path, monkeypatch):
    path = csv_file(tmp_path, "gene,c1,c2\nMYC,1,2\nTP53,3,4\n")
    monkeypatch.setattr(data_io, "MAX_DENSE_ELEMENTS", 3)
    with pytest.raises(ExpressionImportError, match="上限"):
        import_expression(path)
    monkeypatch.setattr(data_io, "MAX_FILE_BYTES", 1)
    with pytest.raises(ExpressionImportError, match="文件超过"):
        import_expression(path)


def test_large_finite_counts_normalize_without_overflow(tmp_path):
    path = csv_file(tmp_path, "gene,c1,c2\nMYC,1e308,1e308\nTP53,1e308,1e308\n")
    np.testing.assert_allclose(import_expression(path, scale="counts", target_sum=10)["values"], [math.log1p(5)] * 2)


def _write_h5ad(tmp_path, matrix, genes, *, symbols=None, biotypes=None, counts=None, raw=None):
    ad = pytest.importorskip("anndata")
    pd = pytest.importorskip("pandas")
    var = pd.DataFrame(index=genes)
    if symbols is not None:
        var["gene_symbols"] = symbols
    if biotypes is not None:
        var["gene_biotype"] = biotypes
    obj = ad.AnnData(matrix, var=var)
    if counts is not None:
        obj.layers["counts"] = counts
    if raw is not None:
        obj.raw = raw
    path = tmp_path / "profile.h5ad"
    obj.write_h5ad(path)
    return str(path)


def test_h5ad_dense_log1p_prefers_symbols_and_x(tmp_path):
    path = _write_h5ad(tmp_path, np.asarray([[1., 2.], [3., 4.]]), ["ENSG00001", "ENSG00002"], symbols=["myc", "tp53"], counts=np.asarray([[99., 1.], [99., 1.]]))
    result = import_expression(path)
    assert result["genes"] == ["MYC", "TP53"]
    assert result["values"] == [2, 3]
    assert result["cells_count"] == 2
    assert any("使用 X" in warning for warning in result["warnings"])


def test_h5ad_counts_layer_filter_and_order(tmp_path):
    path = _write_h5ad(tmp_path, np.ones((2, 3)), ["A", "B", "C"],
                        biotypes=["protein_coding", "lncRNA", "protein_coding"],
                        counts=np.asarray([[2., 100., 4.], [4., 200., 8.]]))
    result = import_expression(path, scale="counts", target_sum=9)
    assert result["genes"] == ["A", "C"]
    np.testing.assert_allclose(result["values"], np.log1p([3, 6]))
    assert result["input_scale"] == "counts"
    assert result["output_scale"] == "log1p"
    assert result["normalization_target_sum"] == 9.0
    assert result["aggregation"] == "mean_counts_then_normalize_log1p"
    assert any("layers.counts" in warning for warning in result["warnings"])


def test_h5ad_raw_uses_matching_var(tmp_path):
    ad = pytest.importorskip("anndata")
    pd = pytest.importorskip("pandas")
    raw = ad.AnnData(np.asarray([[3., 6., 3.]]), var=pd.DataFrame(index=["MYC", "TP53", "BCL2"]))
    path = _write_h5ad(tmp_path, np.asarray([[1., 2.]]), ["X", "Y"], raw=raw)
    result = import_expression(path, scale="counts", target_sum=12)
    assert result["genes"] == ["MYC", "TP53", "BCL2"]
    np.testing.assert_allclose(result["values"], np.log1p([3, 6, 3]))
    assert any("raw.X" in warning for warning in result["warnings"])


@pytest.mark.parametrize("kind", ["csr", "csc"])
def test_h5ad_sparse_never_densifies_matrix(tmp_path, monkeypatch, kind):
    sp = pytest.importorskip("scipy.sparse")
    cls = sp.csr_matrix if kind == "csr" else sp.csc_matrix
    path = _write_h5ad(tmp_path, cls([[0., 2.], [3., 1.], [0., 3.]]), ["MYC", "TP53"])
    def forbidden(*args, **kwargs):
        raise AssertionError("Sparse matrix densification is prohibited")
    monkeypatch.setattr(sp.csr_matrix, "toarray", forbidden)
    monkeypatch.setattr(sp.csc_matrix, "toarray", forbidden)
    monkeypatch.setattr(data_io, "BLOCK_ELEMENTS", 2)
    result = import_expression(path, scale="counts", target_sum=3)
    np.testing.assert_allclose(result["values"], np.log1p([1, 2]))


@pytest.mark.parametrize("value", [np.nan, np.inf, -1.0])
def test_h5ad_invalid_values(tmp_path, value):
    sp = pytest.importorskip("scipy.sparse")
    path = _write_h5ad(tmp_path, sp.csr_matrix([[1., value]]), ["MYC", "TP53"])
    with pytest.raises(ExpressionImportError):
        import_expression(path)


def test_h5ad_invalid_excluded_gene_still_rejected(tmp_path):
    path = _write_h5ad(tmp_path, np.asarray([[1., -1.]]), ["MYC", "MALAT1"], biotypes=["protein_coding", "lncRNA"])
    with pytest.raises(ExpressionImportError, match="负值"):
        import_expression(path)


def test_h5ad_no_protein_coding_rejected(tmp_path):
    path = _write_h5ad(tmp_path, np.asarray([[1.]]), ["MALAT1"], biotypes=["lncRNA"])
    with pytest.raises(ExpressionImportError, match="protein_coding"):
        import_expression(path)


def test_h5ad_auxiliary_preflight_limit(tmp_path, monkeypatch):
    path = _write_h5ad(tmp_path, np.asarray([[1., 2.]]), ["MYC", "TP53"], counts=np.asarray([[1., 2.]]))
    monkeypatch.setattr(data_io, "MAX_AUX_BYTES", 1)
    with pytest.raises(ExpressionImportError, match="辅助层"):
        import_expression(path)


def test_h5ad_shape_limit_before_anndata_load(tmp_path, monkeypatch):
    path = _write_h5ad(tmp_path, np.asarray([[1., 2.], [3., 4.]]), ["MYC", "TP53"])
    monkeypatch.setattr(data_io, "MAX_DENSE_ELEMENTS", 3)
    with pytest.raises(ExpressionImportError, match="上限"):
        import_expression(path)


def test_h5ad_external_link_rejected(tmp_path):
    h5py = pytest.importorskip("h5py")
    path = _write_h5ad(tmp_path, np.asarray([[1., 2.]]), ["MYC", "TP53"])
    with h5py.File(path, "a") as file:
        file["external_object"] = h5py.ExternalLink("other.h5", "/data")
    with pytest.raises(ExpressionImportError, match="外部"):
        import_expression(path)


def test_h5ad_source_external_link_rejected_before_resolution(tmp_path):
    h5py = pytest.importorskip("h5py")
    path = tmp_path / "external.h5ad"
    with h5py.File(path, "w") as file:
        file["X"] = h5py.ExternalLink("does-not-exist.h5", "/data")
    with pytest.raises(ExpressionImportError, match="外部"):
        import_expression(str(path))


def test_h5ad_counts_x_fallback_and_duplicate_symbols(tmp_path):
    path = _write_h5ad(tmp_path, np.asarray([[2., 4., 2.]]), ["g1", "g2", "g3"], symbols=["MYC", "myc", "TP53"])
    result = import_expression(path, scale="counts", target_sum=8)
    assert result["genes"] == ["MYC", "TP53"]
    np.testing.assert_allclose(result["values"], np.log1p([6, 2]))
    assert any("使用 X" in warning for warning in result["warnings"])


def test_h5ad_sparse_counts_layer(tmp_path, monkeypatch):
    sp = pytest.importorskip("scipy.sparse")
    path = _write_h5ad(tmp_path, np.ones((2, 2)), ["MYC", "TP53"], counts=sp.csr_matrix([[2., 4.], [4., 8.]]))
    def forbidden(*args, **kwargs):
        raise AssertionError("Sparse densification")
    monkeypatch.setattr(sp.csr_matrix, "toarray", forbidden)
    np.testing.assert_allclose(import_expression(path, scale="counts", target_sum=9)["values"], np.log1p([3, 6]))


def test_h5ad_sparse_nnz_limit(tmp_path, monkeypatch):
    sp = pytest.importorskip("scipy.sparse")
    path = _write_h5ad(tmp_path, sp.csr_matrix([[1., 2.]]), ["MYC", "TP53"])
    monkeypatch.setattr(data_io, "MAX_SPARSE_NNZ", 1)
    with pytest.raises(ExpressionImportError, match="非零元素"):
        import_expression(path)


def test_h5ad_empty_matrix(tmp_path):
    path = _write_h5ad(tmp_path, np.zeros((0, 2)), ["MYC", "TP53"])
    with pytest.raises(ExpressionImportError, match="矩阵为空"):
        import_expression(path)


def test_h5ad_ensembl_names_rejected(tmp_path):
    path = _write_h5ad(tmp_path, np.ones((1, 2)), ["ENSG00000141510", "ENSG00000136997"])
    with pytest.raises(ExpressionImportError, match=r"var\['gene_symbols'\]"):
        import_expression(path)
