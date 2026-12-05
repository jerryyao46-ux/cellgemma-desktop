"""Real, local two-stage CellGemma inference, based on Google's public model card.

No model, tensor library, network call, or synthetic biological result is created at
import time. Numeric expression is reconstructed ONLY from generated signed genes
and the matching official ExpressionDecoder. All model assets must already exist.

Reference: https://huggingface.co/google/cellgemma-e4b
Model-card revision: 6212145e0131d3744171739ea5232afc6aaa7c76

Adapted from Google DeepMind's Apache-2.0 CellGemma reference examples.
Original preamble, turn format and ExpressionDecoder math are retained.
Modifications by CellGemma Desktop contributors: Windows CPU/CUDA loading,
validated profiles, cancellation, gene-space diagnostics and observation-scale
checks. See NOTICE, LICENSE and THIRD_PARTY_NOTICES.md for attribution.
"""
from __future__ import annotations

import gc
import importlib.metadata
import json
import math
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

MODEL_ID = "google/cellgemma-e4b"
REFERENCE_REVISION = "6212145e0131d3744171739ea5232afc6aaa7c76"
PREAMBLE = (
    "Examine how the single-cell sample, captured in 'Source:', responds "
    "transcriptionally to the perturbation under the stated experimental "
    "conditions. You are given the dataset-wide average prediction in 'Mean "
    "Global prediction:' and you need to predict the residual from that mean "
    "to the true final expression."
)
DATASETS = (
    ("tahoe", "Tahoe · single-cell drug screens", "chemical"),
    ("emeraldbay", "EmeraldBay · single-cell drug screens", "chemical"),
    ("sciplex", "SciPlex · single-cell drug screens", "chemical"),
    ("l1000", "L1000 · bulk drug screens", "chemical"),
    ("hepg2", "HepG2 · CRISPRi", "genetic"),
    ("jurkat", "Jurkat · CRISPRi", "genetic"),
    ("k562", "K562 · CRISPRi", "genetic"),
    ("rpe1", "RPE1 · CRISPRi", "genetic"),
    ("vcc", "VCC · stem-cell CRISPR", "genetic"),
    ("norman", "Norman · combinatorial CRISPRa", "genetic"),
    ("parse", "Parse · PBMC cytokines", "cytokine"),
    ("dong", "Dong · PBMC cytokines", "cytokine"),
    ("tisch", "TISCH · clinical cohorts", "clinical"),
)
DATASET_IDS = {x[0] for x in DATASETS}
Progress = Callable[[str, float | None], None]


class InferenceCancelled(RuntimeError):
    """A cooperative cancellation; no partial expression is returned as final."""


def _notify(progress: Progress | None, stage: str, fraction: float | None = None) -> None:
    if progress is not None:
        progress(stage, fraction)


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise InferenceCancelled("Prediction cancelled.")


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _clean_field(value: Any, label: str, limit: int = 10000) -> str:
    text = str(value or "").strip()
    if not text or len(text) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters.")
    if any(c in text for c in ("\r", "\n", "\x00", "<|", "|>")):
        raise ValueError(f"{label} must be one plain-text line.")
    return text


def _gene_symbols(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,;\s]+", value.strip())
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("Select at least one HGNC gene symbol.")
    genes = []
    for item in value:
        symbol = str(item).strip().upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,39}", symbol):
            raise ValueError(f"Invalid gene symbol: {symbol!r}")
        if symbol in genes:
            raise ValueError(f"Duplicate perturbation gene: {symbol}")
        genes.append(symbol)
    return genes


def validate_concentration(value: Any) -> str:
    """Validate one finite, nonnegative dose with a declared supported unit."""
    text = _clean_field(value, "Concentration", 200)
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-zµμ%].*)", text)
    if not match:
        raise ValueError("Concentration requires a single finite nonnegative number and explicit units, for example '0.5 uM', '5e-1uM', or '1 mg/mL'.")
    number, unit = match.groups()
    magnitude = float(number)
    if not math.isfinite(magnitude) or magnitude < 0:
        raise ValueError("Concentration must be finite and nonnegative; NaN, infinity, and negative doses are invalid.")
    normalized_unit = unit.strip().replace("µ", "u").replace("μ", "u").replace("/ml", "/mL").replace("/l", "/L")
    accepted = {
        "M", "mM", "uM", "nM", "pM", "fM", "aM",
        "mol/L", "mmol/L", "umol/L", "nmol/L", "pmol/L",
        "g/L", "mg/L", "ug/L", "ng/L", "pg/L",
        "g/mL", "mg/mL", "ug/mL", "ng/mL", "pg/mL",
        "%", "% v/v", "% w/v", "U/mL", "IU/mL",
    }
    if normalized_unit not in accepted:
        raise ValueError(f"Unrecognized concentration unit {unit!r}; use an explicit supported unit such as M, mM, uM/µM/μM, nM, pM, mg/mL, ng/mL, mol/L, or %. No unit conversion was guessed.")
    return text


def build_perturbation(perturbation: dict, kg: dict[str, str]) -> str:
    """Use the field formats actually documented by Google, not chat questions."""
    kind = perturbation.get("kind")
    if kind == "chemical":
        name = _clean_field(perturbation.get("name"), "Drug name", 500)
        smiles = _clean_field(perturbation.get("smiles"), "Drug SMILES", 10000)
        concentration = validate_concentration(perturbation.get("concentration"))
        return f"Drug name: {name}\nDrug SMILES: {smiles}\nConcentration: {concentration}"
    if kind in ("genetic", "cytokine"):
        genes = _gene_symbols(perturbation.get("genes") or perturbation.get("name"))
        missing = [g for g in genes if g not in kg or not str(kg[g]).strip()]
        if missing:
            raise ValueError("No official knowledge-graph sentence for: " + ", ".join(missing))
        if kind == "genetic":
            return "\n".join(f"Gene knockdown: {kg[g].strip()}" for g in genes)
        # Model card: cytokine gene name followed by its knowledge-graph sentence.
        return "\n".join(f"{g} {kg[g].strip()}" for g in genes)
    if kind == "clinical":
        return _clean_field(perturbation.get("treatment") or perturbation.get("name"), "Clinical treatment")
    raise ValueError("Perturbation kind must be chemical, genetic, cytokine, or clinical.")


def _validate_profile(profile: dict, label: str) -> tuple[list[str], Any]:
    import numpy as np

    if not isinstance(profile, dict):
        raise ValueError(f"{label} must be a genes/values object.")
    raw_genes = profile.get("genes", [])
    if not isinstance(raw_genes, (list, tuple)):
        raise ValueError(f"{label}.genes must be a list of HGNC symbols.")
    genes = [str(g).strip().upper() for g in raw_genes]
    if not genes or any(not g for g in genes) or len(set(genes)) != len(genes):
        raise ValueError(f"{label} needs nonempty, unique gene symbols (case-insensitive).")
    malformed = [g for g in genes if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,79}", g)]
    if malformed:
        raise ValueError(f"{label} contains malformed gene symbols: {malformed[:5]}")
    try:
        values = np.asarray(profile.get("values", []), dtype=np.float32)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{label} values must be numeric.") from exc
    if values.ndim != 1 or len(values) != len(genes):
        raise ValueError(f"{label} genes and values must have equal one-dimensional lengths.")
    if not np.isfinite(values).all() or np.any(values < 0):
        raise ValueError(f"{label} values must be finite, nonnegative normalized log1p expression.")
    return genes, values


def top_genes(values: Any, genes: list[str], k: int = 1000) -> str:
    import numpy as np

    # Exact ordering rule in the official model card, including ties.
    ranked = [genes[i] for i in np.argsort(values)[::-1] if values[i] > 0]
    return " ".join(ranked[:k])


def build_prompt(perturbation_text: str, genes: list[str], control: Any, baseline: Any) -> str:
    return (
        f"{PREAMBLE}\n\n{perturbation_text}\n\n"
        f"Source: {top_genes(control, genes)}\n\n"
        f"Mean Global prediction: {top_genes(baseline, genes)}\n"
        "Target: "
    )


def parse_genes(text: str, gene_to_idx: dict[str, int]) -> tuple[list[str], list[str], dict]:
    """Preserve directional ranks and first occurrence, report malformed output."""
    up, down, seen = [], [], set()
    unknown, duplicate, other = [], [], 0
    for token in text.split():
        if len(token) < 2 or token[0] not in "+-":
            other += 1
            continue
        gene = token[1:].upper()
        if gene not in gene_to_idx:
            unknown.append(token)
            continue
        if gene in seen:
            duplicate.append(token)
            continue
        seen.add(gene)
        (up if token[0] == "+" else down).append(gene)
    return up, down, {
        "unknown_gene_tokens": unknown,
        "duplicate_gene_tokens": duplicate,
        "other_token_count": other,
    }


def create_expression_decoder(input_dim: int, hidden_dims: list[int]):
    """Create the architecture from the official README, importing torch lazily."""
    import torch
    from torch import nn

    class ExpressionDecoder(nn.Module):
        def __init__(self):
            super().__init__()
            self.input_dim = input_dim
            self.max_exp_arg = 88.0
            self.bn0 = nn.BatchNorm1d(input_dim + 1)
            layers, width = [self.bn0], input_dim + 1
            for hidden in hidden_dims:
                layers += [nn.Linear(width, hidden), nn.ReLU()]
                width = hidden
            self.mlp = nn.Sequential(*layers, nn.Linear(width, 1))

        def forward(self, features, control_expression):
            eps, ctrl = 1e-6, control_expression.view(-1, 1)
            x = self.mlp(torch.cat([features, ctrl], dim=1))
            ctrl_safe = ctrl - torch.where(x >= 0, eps, -eps)
            exp_term = (x / ctrl_safe).clamp(max=self.max_exp_arg)
            neg_delta = ctrl_safe * (torch.exp(exp_term) - 1.0)
            return torch.where(x > 0, x, neg_delta) + eps

    return ExpressionDecoder()


def reconstruct(text: str, genes: list[str], control: Any, baseline: Any, decoder):
    """Official 12-feature MLP reconstruction; no short-output rank inflation."""
    import numpy as np
    import torch

    gene_to_idx = {g: i for i, g in enumerate(genes)}
    up, down, diagnostics = parse_genes(text, gene_to_idx)
    if not (up or down):
        raise RuntimeError("The model produced no signed genes present in this expression profile; no prediction was fabricated.")
    residual = np.zeros_like(baseline, dtype=np.float32)
    task_oh = [0.0] * 7 + [1.0]
    features, controls, indices = [], [], []
    for is_up, group in ((1.0, up), (0.0, down)):
        for rank, gene in enumerate(group):
            index = gene_to_idx[gene]
            features.append([is_up, float(rank), float(len(up)), float(len(down))] + task_oh)
            controls.append(float(baseline[index]))
            indices.append(index)
    with torch.inference_mode():
        values = decoder(
            torch.tensor(features, dtype=torch.float32),
            torch.tensor(controls, dtype=torch.float32),
        ).detach().cpu().numpy().reshape(-1)
    if not np.isfinite(values).all():
        raise RuntimeError("ExpressionDecoder returned non-finite values.")
    residual[indices] = values
    predicted = baseline + residual
    if np.min(predicted) < -1e-4:
        raise RuntimeError("ExpressionDecoder returned negative expression beyond floating-point tolerance.")
    # The published activation is nonnegative analytically; remove float32 roundoff only.
    predicted = np.maximum(predicted, 0.0)
    residual = predicted - baseline
    return predicted, predicted - control, residual, up, down, diagnostics


def _pearson(x, y) -> float | None:
    import numpy as np

    if len(x) < 2 or float(np.std(x)) == 0.0 or float(np.std(y)) == 0.0:
        return None
    value = float(np.corrcoef(x, y)[0, 1])
    return value if math.isfinite(value) else None


def truncation_warning(max_new_tokens: int) -> str:
    if max_new_tokens < 8192:
        return (
            f"Generation reached the requested {max_new_tokens}-token limit without an EOS token. "
            "This is a shorter budget than the official 8192-token evaluation setting; "
            "ExpressionDecoder uses the resulting capped directional ranks/counts."
        )
    return (
        "Generation reached the official 8192-token generation budget without an EOS token. "
        "The requested budget matches the official evaluation setting, but output is length-capped rather than naturally terminated; "
        "ExpressionDecoder uses the capped directional ranks/counts."
    )


def _profile_warnings(profile: dict | None) -> list[str]:
    values = (profile or {}).get("warnings", [])
    if isinstance(values, str):
        return [values]
    return [value for value in values if isinstance(value, str)] if isinstance(values, (list, tuple)) else []


def comparison_settings(control_profile: dict | None, observed_profile: dict) -> tuple[dict, list[str]]:
    """Report declared normalization conflicts, without certifying assay calibration."""
    def settings(profile: dict | None, official: bool = False) -> dict:
        profile = profile or {}
        raw_target = profile.get("normalization_target_sum", profile.get("target_sum"))
        target = None
        if not isinstance(raw_target, bool):
            try:
                number = float(raw_target)
                if math.isfinite(number) and number > 0:
                    target = number
            except (TypeError, ValueError, OverflowError):
                pass
        output_scale = profile.get("output_scale")
        if official:
            output_scale = "log1p"
        return {"output_scale": str(output_scale).lower() if output_scale else None, "normalization_target_sum": target}

    control = settings(control_profile, official=control_profile is None)
    observed = settings(observed_profile)
    conflicts = []
    if control["output_scale"] and observed["output_scale"] and control["output_scale"] != observed["output_scale"]:
        conflicts.append(f"output scales differ: control={control['output_scale']}, observed={observed['output_scale']}")
    targets = (control["normalization_target_sum"], observed["normalization_target_sum"])
    if all(value is not None for value in targets) and not math.isclose(targets[0], targets[1], rel_tol=1e-9, abs_tol=0.0):
        conflicts.append(f"normalization target sums differ: control={targets[0]:g}, observed={targets[1]:g}")
    if conflicts:
        reason = "; ".join(conflicts)
        warning = "Observed comparison is not comparable: " + reason + ". Observed rows are retained, but MAE/RMSE and Pearson comparison metrics are suppressed."
    else:
        reason = "No declared normalization conflict; assay and expression calibration remain unverified."
        warning = "Observed calibration is unverified: matched gene symbols and nonnegative log1p values do not establish equal library normalization, gene denominator, cell context, or assay. Computed comparison metrics are conditional on those inputs being matched."
    metadata = {
        "comparison_comparable": not conflicts,
        "calibration_verified": False,
        "comparison_reason": reason,
        "control_normalization": control,
        "observed_normalization": observed,
    }
    warnings = ["Observed import: " + message for message in _profile_warnings(observed_profile)]
    warnings.append(warning)
    return metadata, warnings


def observed_metrics(genes, control, baseline, predicted, observed, comparison: dict) -> tuple[dict, list[str]]:
    """Score aligned expression only when declared preprocessing is not conflicting."""
    import numpy as np

    observed_map = dict(zip(*observed))
    indices = [i for i, gene in enumerate(genes) if gene in observed_map]
    metrics = {key: comparison[key] for key in ("comparison_comparable", "calibration_verified", "comparison_reason")}
    metrics["observed_gene_count"] = len(indices)
    metrics["observed_unmatched_gene_count"] = len(observed_map) - len(indices)
    warnings = []
    if not indices:
        warnings.append("Observed and predicted profiles have no matching genes; correlation/error metrics were not calculated.")
        return metrics, warnings
    if not comparison["comparison_comparable"]:
        return metrics, warnings
    truth = np.asarray([observed_map[genes[i]] for i in indices], dtype=np.float64)
    pred = predicted[indices].astype(np.float64)
    ctrl = control[indices].astype(np.float64)
    errors = pred - truth
    metrics.update({
        "observed_mae": float(np.mean(np.abs(errors))),
        "observed_rmse": float(np.sqrt(np.mean(errors ** 2))),
        "observed_pearson": _pearson(pred, truth),
        "observed_pearson_delta": _pearson(pred - ctrl, truth - ctrl),
        "mean_global_pearson_delta": _pearson(baseline[indices] - ctrl, truth - ctrl),
    })
    return metrics, warnings


class CellGemmaEngine:
    """Thread-serialized local inference with explicit load/cancel/unload states."""

    def __init__(self, model_dir: str):
        self.model_dir = Path(model_dir).expanduser().resolve()
        self._model = None
        self._tokenizer = None
        self._controls = None
        self._kg = None
        self._decoders: dict[str, tuple[Any, dict]] = {}
        self._operation_lock = threading.RLock()
        self._data_lock = threading.RLock()
        self.device = "not_loaded"
        self.dtype = "not_loaded"
        self._requested_device = "auto"
        self._state = "not_loaded"
        self._error = ""

    def _asset(self, relative: str) -> Path:
        path = self.model_dir / relative
        if not path.is_file() or path.stat().st_size == 0:
            raise FileNotFoundError(f"Missing official model asset: {path}. Complete the model download first.")
        return path

    def _missing_assets(self) -> list[str]:
        required = ["config.json", "tokenizer.json", "tokenizer_config.json", "controls_sample.json", "kg_sentences.json"]
        for name in DATASET_IDS:
            required += [f"decoders/{name}/{part}" for part in ("config.json", "model.safetensors", "mean_delta_global.json")]
        index_path = self.model_dir / "model.safetensors.index.json"
        try:
            if index_path.is_file():
                index = _read_json(index_path)
                required += sorted(set(index["weight_map"].values()))
            else:
                required.append("model.safetensors")
        except (OSError, ValueError, KeyError, TypeError):
            required.append("model.safetensors.index.json (invalid)")
        return [name for name in required if not (self.model_dir / name).is_file() or (self.model_dir / name).stat().st_size == 0]

    def status(self) -> dict:
        missing = self._missing_assets()
        return {
            "downloaded": not missing,
            "loaded": self._model is not None,
            "device": self.device,
            "dtype": self.dtype,
            "state": self._state,
            "error": self._error,
            "missing_assets": missing,
            "model_dir": str(self.model_dir),
            "model_id": MODEL_ID,
        }

    def _load_controls(self) -> dict:
        with self._data_lock:
            if self._controls is None:
                data = _read_json(self._asset("controls_sample.json"))
                if not isinstance(data, dict):
                    raise ValueError("Invalid controls_sample.json: expected dataset map.")
                self._controls = data
            return self._controls

    def _load_kg(self) -> dict:
        with self._data_lock:
            if self._kg is None:
                self._kg = _read_json(self._asset("kg_sentences.json"))
            return self._kg

    def catalog(self) -> dict:
        controls, error = {}, None
        if (self.model_dir / "controls_sample.json").is_file():
            try:
                controls = self._load_controls()
            except (ValueError, OSError) as exc:
                error = str(exc)
        datasets = []
        for ident, label, group in DATASETS:
            item = controls.get(ident, {})
            cells = []
            for index, cell in enumerate(item.get("cells", [])):
                # Use metadata actually present; never infer A549 just from 'tahoe'.
                parts = [str(cell[k]) for k in ("cell_type", "cell_line", "donor", "cell_id") if cell.get(k) is not None]
                cells.append({"index": index, "label": " · ".join(parts) or f"Control {index}"})
            datasets.append({
                "id": ident, "label": label, "group": group,
                "cell_count": len(cells), "cells": cells,
                "gene_count": len(item.get("genes", [])),
                "has_reference_controls": bool(cells),
                "reference_controls_published": ident in ("tahoe", "k562"),
                "requires_custom_control": ident not in ("tahoe", "k562") and not bool(cells),
                "reference_controls_downloaded": bool(controls),
                "decoder_downloaded": all((self.model_dir / "decoders" / ident / part).is_file() for part in ("config.json", "model.safetensors", "mean_delta_global.json")),
            })
        return {"datasets": datasets, "data_error": error}

    def _load_decoder(self, dataset: str):
        if dataset in self._decoders:
            return self._decoders[dataset]
        import safetensors.torch

        config = _read_json(self._asset(f"decoders/{dataset}/config.json"))
        if config.get("input_dim") != 12:
            raise ValueError(f"Unexpected decoder input_dim: {config.get('input_dim')} (expected 12).")
        decoder = create_expression_decoder(config["input_dim"], config["hidden_dims"])
        weights = safetensors.torch.load_file(str(self._asset(f"decoders/{dataset}/model.safetensors")), device="cpu")
        decoder.load_state_dict(weights, strict=True)
        decoder.eval()
        means = _read_json(self._asset(f"decoders/{dataset}/mean_delta_global.json"))
        means = {str(k).upper(): float(v) for k, v in means.items()}
        if not all(math.isfinite(v) for v in means.values()):
            raise ValueError("Mean-global deltas contain non-finite values.")
        self._decoders[dataset] = decoder, means
        return decoder, means

    def _select_device(self, requested: str):
        import torch

        if requested not in ("auto", "cuda", "cpu"):
            raise ValueError("device must be auto, cuda, or cpu.")
        device = "cuda" if requested == "auto" and torch.cuda.is_available() else requested
        if device == "auto":
            device = "cpu"
        if device == "cuda":
            if not torch.cuda.is_available():
                raise RuntimeError("CUDA was selected, but this Python environment has no available CUDA device.")
            dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        else:
            dtype = torch.float32
        return device, dtype

    def load(self, progress: Progress | None = None, cancel_event: threading.Event | None = None, *, device: str = "auto") -> dict:
        with self._operation_lock:
            _check_cancel(cancel_event)
            if device not in ("auto", "cuda", "cpu"):
                raise ValueError("device must be auto, cuda, or cpu.")
            self._requested_device = device
            if self._model is not None:
                selected, _ = self._select_device(device)
                if self.device == selected:
                    return self.status()
                self.unload()
            missing = self._missing_assets()
            if missing:
                raise FileNotFoundError("Model download is incomplete. Missing: " + ", ".join(missing[:8]))
            self._state, self._error = "loading", ""
            _notify(progress, "Importing PyTorch and Transformers", None)
            model = None
            try:
                import torch
                import transformers
                from transformers import AutoModelForCausalLM, AutoTokenizer

                device, dtype = self._select_device(self._requested_device)
                self.device, self.dtype = device, str(dtype).replace("torch.", "")
                _check_cancel(cancel_event)
                _notify(progress, f"Loading official tokenizer · Transformers {transformers.__version__}", 0.05)
                tokenizer = AutoTokenizer.from_pretrained(str(self.model_dir), local_files_only=True, trust_remote_code=False)
                _check_cancel(cancel_event)
                _notify(progress, f"Loading CellGemma weights on {device} ({self.dtype})", None)
                # SDPA uses native PyTorch CPU/CUDA kernels; no FlashAttention/Triton
                # build, Apple MLX dependency, remote code, or torch.compile required.
                kwargs = dict(
                    dtype=dtype, local_files_only=True, trust_remote_code=False,
                    attn_implementation="sdpa",
                )
                # No device_map is needed: the supported 96-GB RAM host can stage
                # BF16 weights in CPU RAM before transferring them to its GPU.
                model = AutoModelForCausalLM.from_pretrained(str(self.model_dir), **kwargs)
                _check_cancel(cancel_event)
                _notify(progress, f"Transferring model to {device}", 0.85)
                model = model.to(device).eval()
                _check_cancel(cancel_event)
                self._model, self._tokenizer = model, tokenizer
                self._state = "ready"
                _notify(progress, "Model ready", 1.0)
                return self.status()
            except Exception as exc:
                self._model, self._tokenizer = None, None
                model = None
                self._state = "not_loaded" if isinstance(exc, InferenceCancelled) else "error"
                self._error = str(exc)
                gc.collect()
                if "torch" in locals() and torch.cuda.is_available():
                    torch.cuda.empty_cache()
                raise

    def unload(self) -> dict:
        with self._operation_lock:
            had_model = self._model is not None
            self._model = self._tokenizer = None
            self._decoders.clear()
            self._state, self.device, self.dtype, self._error = "not_loaded", "not_loaded", "not_loaded", ""
            gc.collect()
            if had_model:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            return self.status()

    def _control(self, dataset: str, request: dict, means: dict):
        import numpy as np

        custom = request.get("custom_control")
        warnings = []
        if custom is not None:
            genes, control = _validate_profile(custom, "custom_control")
            label = "Custom normalized log1p expression"
            source = "custom_normalized_log1p"
            index = None
        else:
            data = self._load_controls().get(dataset)
            if not data or not data.get("cells"):
                raise ValueError(f"The published controls_sample.json contains no reference profiles for {dataset}; import a real, assay-matched normalized log1p control. This is not an incomplete model download.")
            index = int(request.get("control_index", 0))
            if index < -1 or index >= len(data["cells"]):
                raise ValueError(f"control_index must be -1 or 0..{len(data['cells']) - 1}.")
            if index == -1:
                values = np.mean(np.asarray([c["expression"] for c in data["cells"]], dtype=np.float64), axis=0)
                label = f"Mean of {len(data['cells'])} official preprocessed control profiles"
                source = "mean_of_official_log1p_controls"
                warnings.append("Mean control averages already-normalized log1p profiles; it is not raw-count pseudobulking and may combine biological contexts.")
            else:
                cell = data["cells"][index]
                values = cell["expression"]
                label = str(cell.get("cell_id", f"Control {index}"))
                source = "official_control"
            genes, control = _validate_profile({"genes": data["genes"], "values": values}, "control")
        original_gene_count = len(genes)
        missing = [g for g in genes if g not in means]
        if missing and custom is not None:
            keep = np.asarray([i for i, g in enumerate(genes) if g in means], dtype=np.int64)
            if not len(keep):
                raise ValueError("Custom control and selected decoder have zero overlapping genes.")
            control = control[keep]
            genes = [genes[i] for i in keep]
            warnings.append(f"Excluded {len(missing)} input genes outside the selected decoder calibration; output covers the {len(genes)} overlapping genes only. Missing decoder genes were not zero-filled.")
        elif missing:
            raise ValueError(f"{len(missing)} official control genes lack the selected decoder's mean-global calibration: {', '.join(missing[:12])}.")
        if custom is not None:
            warnings.extend(_profile_warnings(custom))
            if len(genes) < len(means):
                warnings.append(f"Partial gene space: control covers {len(genes)}/{len(means)} calibrated genes ({len(genes) / len(means):.2%}). Filtering unavailable genes changes generated directional ranks and counts before ExpressionDecoder; this numerical reconstruction is not calibrated as a full-gene result.")
        mean_vec = np.asarray([means[g] for g in genes], dtype=np.float32)
        baseline = np.maximum(0.0, control + mean_vec)
        if not np.any(control > 0):
            raise ValueError("The baseline control has no positive expression values.")
        if len(genes) < 1000:
            warnings.append("The control contains fewer than 1,000 genes; the Source ranking is shorter than the standard training prompt.")
        control_metadata = {
            "control_index": index, "control_label": label, "control_source": source,
            "control_input_gene_count": original_gene_count,
            "control_used_gene_count": len(genes), "decoder_gene_count": len(means),
            "input_gene_coverage": len(genes) / original_gene_count,
            "decoder_gene_coverage": len(genes) / len(means) if means else 0.0,
            "excluded_gene_count": len(missing), "excluded_genes_first_100": missing[:100],
        }
        if custom is not None:
            control_metadata["import_metadata"] = {
                k: custom[k] for k in ("name", "cells_count", "genes_count", "input_scale", "output_scale", "normalization_target_sum", "target_sum", "aggregation") if k in custom
            }
        return genes, control, baseline, control_metadata, warnings

    def _revision(self) -> str:
        for name in ("manifest.json", "download_manifest.json", "model_manifest.json"):
            file = self.model_dir / name
            if file.is_file():
                try:
                    data = _read_json(file)
                    revision = data.get("revision") or data.get("model_revision") or data.get("sha")
                    if revision:
                        return str(revision)
                except (ValueError, OSError, AttributeError):
                    pass
        # A known model-card revision is not proof of local weights' provenance.
        return "local-unverified"

    def predict(self, request: dict, progress: Progress | None = None, cancel_event: threading.Event | None = None) -> dict:
        with self._operation_lock:
            import numpy as np

            _check_cancel(cancel_event)
            started = time.perf_counter()
            dataset = request.get("dataset", "tahoe")
            if dataset not in DATASET_IDS:
                raise ValueError(f"Unknown decoder dataset: {dataset!r}")
            perturbation = request.get("perturbation", {})
            if not isinstance(perturbation, dict):
                raise ValueError("perturbation must be an object.")
            group = next(group for ident, _, group in DATASETS if ident == dataset)
            if perturbation.get("kind") != group:
                raise ValueError(f"Dataset {dataset} is calibrated for {group}, not {perturbation.get('kind')}.")
            max_new_tokens = int(request.get("max_new_tokens", 8192))
            temperature = float(request.get("temperature", 0.7))
            seed = int(request.get("seed", 42))
            if not 1 <= max_new_tokens <= 8192:
                raise ValueError("max_new_tokens must be between 1 and the official 8192-token evaluation limit.")
            if not math.isfinite(temperature) or not 0 <= temperature <= 2:
                raise ValueError("temperature must be finite and between 0 and 2.")
            if not 0 <= seed < 2 ** 32:
                raise ValueError("seed must be an integer between 0 and 2**32-1.")
            _notify(progress, "Preparing official expression control and decoder", 0.0)
            decoder, means = self._load_decoder(dataset)
            genes, control, baseline, control_meta, warnings = self._control(dataset, request, means)
            kg = self._load_kg() if group in ("genetic", "cytokine") else {}
            perturbation_text = build_perturbation(perturbation, kg)
            prompt = build_prompt(perturbation_text, genes, control, baseline)
            observed = _validate_profile(request["observed"], "observed") if request.get("observed") is not None else None
            comparison = None
            if observed is not None:
                comparison, comparison_warnings = comparison_settings(request.get("custom_control"), request["observed"])
                warnings.extend(comparison_warnings)
            _check_cancel(cancel_event)
            requested_device = request.get("device", "auto")
            target_device, _ = self._select_device(requested_device)
            if self._model is not None and self.device != target_device:
                self.unload()
            self._requested_device = requested_device
            self.load(progress, cancel_event, device=requested_device)
            import torch
            from transformers import StoppingCriteria, StoppingCriteriaList

            assert self._model is not None and self._tokenizer is not None
            tokenizer, model = self._tokenizer, self._model
            formatted = f"<bos><|turn>user\n{prompt}<turn|>\n<|turn>model\n"
            inputs = tokenizer(formatted, return_tensors="pt", add_special_tokens=False).to(self.device)
            prompt_tokens = int(inputs["input_ids"].shape[1])
            # Config inherits 131072 positions, but the CellGemma model card says
            # 16K context. Keep within the specialized checkpoint's stated budget.
            if prompt_tokens + max_new_tokens > 16384:
                raise ValueError(f"Prompt ({prompt_tokens}) + output ({max_new_tokens}) exceeds CellGemma's documented 16K context.")
            eot_id = tokenizer.convert_tokens_to_ids("<turn|>")
            eos_ids = [int(tokenizer.eos_token_id)]
            if eot_id is None or eot_id == tokenizer.unk_token_id:
                raise ValueError("The local tokenizer has no Gemma 4 <turn|> token.")
            if eot_id not in eos_ids:
                eos_ids.append(int(eot_id))
            torch.manual_seed(seed)
            if self.device == "cuda":
                torch.cuda.manual_seed_all(seed)
                torch.cuda.reset_peak_memory_stats()
            progress_state = {"last": 0.0}

            class CancelAndProgress(StoppingCriteria):
                def __call__(self, input_ids, scores, **kwargs):
                    generated = int(input_ids.shape[1]) - prompt_tokens
                    now = time.perf_counter()
                    if now - progress_state["last"] >= 0.3:
                        _notify(progress, f"Generating residual genes · {generated}/{max_new_tokens} tokens", generated / max_new_tokens)
                        progress_state["last"] = now
                    return bool(cancel_event is not None and cancel_event.is_set())

            generation_args = dict(
                max_new_tokens=max_new_tokens,
                do_sample=temperature > 0,
                pad_token_id=tokenizer.pad_token_id,
                eos_token_id=eos_ids,
                use_cache=True,
                stopping_criteria=StoppingCriteriaList([CancelAndProgress()]),
            )
            if temperature > 0:
                generation_args["temperature"] = temperature
            _notify(progress, f"Encoding {prompt_tokens} prompt tokens", None)
            generation_started = time.perf_counter()
            with torch.inference_mode():
                output = model.generate(**inputs, **generation_args)
            if self.device == "cuda":
                torch.cuda.synchronize()
            generation_seconds = time.perf_counter() - generation_started
            _check_cancel(cancel_event)
            generated_ids = output[0, prompt_tokens:]
            generated_tokens = int(generated_ids.shape[0])
            ended_on_eos = generated_tokens > 0 and int(generated_ids[-1].item()) in eos_ids
            truncated = generated_tokens >= max_new_tokens and not ended_on_eos
            text = tokenizer.decode(generated_ids, skip_special_tokens=True).strip()
            _notify(progress, "Reconstructing continuous expression with the official decoder", 0.96)
            predicted, delta, residual, up, down, diagnostics = reconstruct(text, genes, control, baseline, decoder)
            filtered_calibrated = sum(token[1:].upper() in means for token in diagnostics["unknown_gene_tokens"])
            diagnostics["filtered_gene_token_count"] = len(diagnostics["unknown_gene_tokens"])
            diagnostics["filtered_calibrated_gene_token_count"] = filtered_calibrated
            diagnostics["retained_signed_gene_count"] = len(up) + len(down)
            if filtered_calibrated:
                warnings.append(f"Filtered {filtered_calibrated} generated signed-gene tokens that have decoder calibration but no control value in this partial profile; reconstruction uses only observed input genes and their actual filtered ranks/counts.")
            if truncated:
                warnings.append(truncation_warning(max_new_tokens))
            if diagnostics["duplicate_gene_tokens"]:
                warnings.append("Duplicate signed genes were deduplicated by first occurrence, following the official Space's parser.")
            if temperature == 0:
                warnings.append("Greedy decoding differs from the official temperature=0.7 sampled evaluation configuration.")
            observed_map = dict(zip(*observed)) if observed is not None else {}
            rows = []
            for i, gene in enumerate(genes):
                row = {
                    "gene": gene, "control": float(control[i]), "mean_global": float(baseline[i]),
                    "predicted": float(predicted[i]), "delta": float(delta[i]), "residual": float(residual[i]),
                }
                if gene in observed_map:
                    row["observed"] = float(observed_map[gene])
                rows.append(row)
            metrics = {
                "gene_count": len(genes), "ranked_up_count": len(up), "ranked_down_count": len(down),
                "filtered_generated_gene_tokens": diagnostics["filtered_gene_token_count"],
                "filtered_calibrated_gene_tokens": filtered_calibrated,
                "positive_delta_count": int(np.sum(delta > 0)), "negative_delta_count": int(np.sum(delta < 0)),
                "mean_absolute_delta": float(np.mean(np.abs(delta))),
                "mean_absolute_residual": float(np.mean(np.abs(residual))),
                "prompt_tokens": prompt_tokens, "generated_tokens": generated_tokens,
                "generation_seconds": generation_seconds,
                "tokens_per_second": generated_tokens / max(generation_seconds, 1e-9),
                "elapsed_seconds": time.perf_counter() - started,
            }
            if self.device == "cuda":
                metrics["peak_gpu_allocated_bytes"] = int(torch.cuda.max_memory_allocated())
            if observed is not None:
                comparison_metrics, comparison_warnings = observed_metrics(genes, control, baseline, predicted, observed, comparison)
                metrics.update(comparison_metrics)
                warnings.extend(comparison_warnings)
            versions = {}
            for package in ("torch", "transformers", "numpy", "safetensors"):
                try:
                    versions[package] = importlib.metadata.version(package)
                except importlib.metadata.PackageNotFoundError:
                    versions[package] = "unknown"
            metadata = {
                "model_id": MODEL_ID, "model_revision": self._revision(),
                "reference_model_card_revision": REFERENCE_REVISION,
                "dataset": dataset, "decoder": dataset, **control_meta,
                "device": self.device, "dtype": self.dtype,
                "parameters": {"max_new_tokens": max_new_tokens, "temperature": temperature, "seed": seed},
                "truncated": truncated, "ended_on_eos": ended_on_eos,
                "expression_scale": "dataset-specific library-normalized log1p",
                "delta_definition": "predicted minus control on the dataset's log1p expression scale; not log2 fold change",
                "residual_definition": "predicted minus clipped mean-global prediction",
                "stage1_sign_reference": "mean_global, not untreated control",
                "warnings": warnings, "parse_diagnostics": diagnostics,
                "observed_comparison": comparison,
                "versions": versions,
            }
            _check_cancel(cancel_event)
            _notify(progress, "Prediction complete", 1.0)
            return {"rows": rows, "text": text, "prompt": prompt, "metrics": metrics, "metadata": metadata}
