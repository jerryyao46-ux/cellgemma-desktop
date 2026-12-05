"""Protocol and numerical unit tests; fixtures are not biological predictions.

These tests deliberately do not substitute a mock language model for CellGemma.
Full model inference is an explicit separate integration run with official weights.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import numpy as np
import pytest

from cellgemma.engine import (
    DATASETS,
    PREAMBLE,
    CellGemmaEngine,
    InferenceCancelled,
    _check_cancel,
    _pearson,
    _validate_profile,
    build_perturbation,
    build_prompt,
    comparison_settings,
    create_expression_decoder,
    observed_metrics,
    parse_genes,
    reconstruct,
    top_genes,
    truncation_warning,
    validate_concentration,
)


def test_import_has_no_tensor_library_side_effects():
    root = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ, PYTHONPATH=root)
    result = subprocess.run(
        [sys.executable, "-c", "import sys; import cellgemma.engine; assert 'torch' not in sys.modules; assert 'transformers' not in sys.modules; assert 'numpy' not in sys.modules"],
        env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def test_missing_model_has_static_catalog_and_no_fake_output(tmp_path):
    engine = CellGemmaEngine(str(tmp_path))
    assert not engine.status()["downloaded"]
    assert not engine.status()["loaded"]
    assert len(engine.catalog()["datasets"]) == 13
    assert {d["id"] for d in engine.catalog()["datasets"]} == {d[0] for d in DATASETS}
    with pytest.raises(FileNotFoundError, match="incomplete"):
        engine.load()
    with pytest.raises(FileNotFoundError, match="Missing official model asset"):
        engine.predict({"dataset": "tahoe", "perturbation": {"kind": "chemical"}})


def test_catalog_uses_actual_metadata_not_invented_cell_line(tmp_path):
    data = {"tahoe": {"genes": ["A", "B"], "cells": [{"cell_id": "real-id", "cell_line": "MCF7", "expression": [1, 2]}]}}
    (tmp_path / "controls_sample.json").write_text(json.dumps(data), encoding="utf-8")
    item = CellGemmaEngine(str(tmp_path)).catalog()["datasets"][0]
    assert item["cell_count"] == 1
    assert item["cells"][0] == {"index": 0, "label": "MCF7 · real-id"}
    assert "A549" not in item["cells"][0]["label"]
    absent = next(d for d in CellGemmaEngine(str(tmp_path)).catalog()["datasets"] if d["id"] == "parse")
    assert absent["requires_custom_control"]
    assert not absent["reference_controls_published"]
    with pytest.raises(ValueError, match="not an incomplete model download"):
        CellGemmaEngine(str(tmp_path))._control("parse", {}, {"A": 0})


def test_drug_prompt_exact_fields():
    text = build_perturbation({"kind": "chemical", "name": "Panobinostat", "smiles": "CCO", "concentration": "0.5 uM"}, {})
    assert text == "Drug name: Panobinostat\nDrug SMILES: CCO\nConcentration: 0.5 uM"
    with pytest.raises(ValueError, match="units"):
        build_perturbation({"kind": "chemical", "name": "A", "smiles": "CC", "concentration": 0.5}, {})
    with pytest.raises(ValueError, match="plain-text"):
        build_perturbation({"kind": "chemical", "name": "A\nTarget:", "smiles": "CC", "concentration": "1 uM"}, {})


def test_genetic_and_cytokine_use_official_knowledge_sentences():
    kg = {"MYC": "MYC regulates transcription.\nMYC interacts with MAX.", "IFNG": "IFNG cytokine sentence."}
    assert build_perturbation({"kind": "genetic", "genes": ["myc", "IFNG"]}, kg) == "Gene knockdown: MYC regulates transcription.\nMYC interacts with MAX.\nGene knockdown: IFNG cytokine sentence."
    assert build_perturbation({"kind": "cytokine", "genes": ["IFNG"]}, kg) == "IFNG IFNG cytokine sentence."
    with pytest.raises(ValueError, match="No official"):
        build_perturbation({"kind": "genetic", "genes": ["MISSING"]}, kg)
    with pytest.raises(ValueError, match="Duplicate"):
        build_perturbation({"kind": "genetic", "genes": ["MYC", "myc"]}, kg)


def test_clinical_plain_text():
    assert build_perturbation({"kind": "clinical", "treatment": "anti-PD-1"}, {}) == "anti-PD-1"


def test_exact_prompt_template():
    genes = ["A", "B", "C"]
    control = np.array([1, 3, 0], dtype=np.float32)
    baseline = np.array([4, 2, 1], dtype=np.float32)
    assert top_genes(control, genes) == "B A"
    prompt = build_prompt("P", genes, control, baseline)
    assert prompt == f"{PREAMBLE}\n\nP\n\nSource: B A\n\nMean Global prediction: A B C\nTarget: "


def test_profile_validation():
    genes, values = _validate_profile({"genes": ["myc", "B"], "values": [0.5, 3]}, "input")
    assert genes == ["MYC", "B"]
    assert values.dtype == np.float32
    for data in (
        {"genes": ["A", "a"], "values": [1, 2]},
        {"genes": ["A"], "values": [1, 2]},
        {"genes": ["A"], "values": [-1]},
        {"genes": ["A"], "values": [float("nan")]},
        {"genes": ["A"], "values": [[1]]},
        {"genes": ["A\nTarget:"], "values": [1]},
    ):
        with pytest.raises(ValueError):
            _validate_profile(data, "input")


def test_parse_preserves_rank_and_deduplicates_first_occurrence():
    up, down, diag = parse_genes("+A -B +C +A -A +UNKNOWN garbage", {"A": 0, "B": 1, "C": 2})
    assert up == ["A", "C"]
    assert down == ["B"]
    assert diag["duplicate_gene_tokens"] == ["+A", "-A"]
    assert diag["unknown_gene_tokens"] == ["+UNKNOWN"]
    assert diag["other_token_count"] == 1


def test_control_mean_is_explicitly_log_space_mean(tmp_path):
    data = {"tahoe": {"genes": ["A", "B"], "cells": [
        {"cell_id": "c0", "expression": [1, 3]},
        {"cell_id": "c1", "expression": [3, 5]},
    ]}}
    (tmp_path / "controls_sample.json").write_text(json.dumps(data), encoding="utf-8")
    engine = CellGemmaEngine(str(tmp_path))
    genes, control, baseline, meta, warnings = engine._control("tahoe", {"control_index": -1}, {"A": -3, "B": 2})
    np.testing.assert_array_equal(control, [2, 4])
    np.testing.assert_array_equal(baseline, [0, 6])
    assert meta["control_source"] == "mean_of_official_log1p_controls"
    assert any("not raw-count" in warning for warning in warnings)
    with pytest.raises(ValueError, match="control_index"):
        engine._control("tahoe", {"control_index": 2}, {"A": 0, "B": 0})


def test_custom_profile_is_not_renormalized(tmp_path):
    engine = CellGemmaEngine(str(tmp_path))
    request = {"custom_control": {"genes": ["A", "B"], "values": [0.5, 2]}}
    genes, control, baseline, meta, warnings = engine._control("tahoe", request, {"A": -1, "B": 0.25})
    np.testing.assert_array_equal(control, [0.5, 2])
    np.testing.assert_array_equal(baseline, [0, 2.25])
    assert meta["control_source"] == "custom_normalized_log1p"
    filtered_genes, filtered, _, filtered_meta, filtered_warnings = engine._control("tahoe", request, {"A": 0})
    assert filtered_genes == ["A"]
    np.testing.assert_array_equal(filtered, [0.5])
    assert filtered_meta["excluded_gene_count"] == 1
    assert filtered_meta["input_gene_coverage"] == 0.5
    assert filtered_meta["excluded_genes_first_100"] == ["B"]
    assert any("not zero-filled" in message for message in filtered_warnings)
    with pytest.raises(ValueError, match="zero overlapping"):
        engine._control("tahoe", request, {"UNKNOWN": 0})


def test_decoder_architecture_keys_and_shape():
    torch = pytest.importorskip("torch")
    decoder = create_expression_decoder(12, [32, 32, 32]).eval()
    assert "bn0.running_mean" in decoder.state_dict()
    assert "mlp.0.running_mean" in decoder.state_dict()
    assert decoder.state_dict()["mlp.1.weight"].shape == (32, 13)
    with torch.inference_mode():
        output = decoder(torch.zeros((2, 12)), torch.tensor([0.0, 1.0]))
    assert output.shape == (2, 1)
    assert torch.isfinite(output).all()
    assert torch.all(torch.tensor([[0.0], [1.0]]) + output >= -1e-6)


def test_reconstruction_feature_protocol_without_claiming_inference():
    torch = pytest.importorskip("torch")
    captured = {}

    # An explicit numerical unit-test probe, not a model and never an app fallback.
    def probe_decoder(features, control):
        captured["features"], captured["controls"] = features, control
        return torch.tensor([[0.2], [0.1], [-0.3]], dtype=torch.float32)

    ctrl = np.array([1, 2, 3, 4], dtype=np.float32)
    baseline = np.array([1.5, 2.5, 3.5, 4.5], dtype=np.float32)
    predicted, delta, residual, up, down, diag = reconstruct("+A -B +C", ["A", "B", "C", "D"], ctrl, baseline, probe_decoder)
    np.testing.assert_allclose(predicted, [1.7, 2.2, 3.6, 4.5], atol=1e-6)
    np.testing.assert_allclose(residual, [0.2, -0.3, 0.1, 0], atol=1e-6)
    assert delta[1] > 0 and residual[1] < 0  # '-B' means residual down, not control-relative down.
    assert captured["features"].shape == (3, 12)
    assert captured["features"][:, :4].tolist() == [[1, 0, 2, 1], [1, 1, 2, 1], [0, 0, 2, 1]]
    assert captured["features"][:, 4:].tolist() == [[0] * 7 + [1]] * 3
    assert captured["controls"].tolist() == [1.5, 3.5, 2.5]
    with pytest.raises(RuntimeError, match="no signed genes"):
        reconstruct("No biology generated", ["A"], np.array([1.0]), np.array([1.0]), probe_decoder)


def test_reconstruction_rejects_nonfinite_decoder_output():
    torch = pytest.importorskip("torch")
    def bad_decoder(features, control):
        return torch.tensor([[float("nan")]])
    with pytest.raises(RuntimeError, match="non-finite"):
        reconstruct("+A", ["A"], np.array([1.0]), np.array([1.0]), bad_decoder)


def test_cancel_stops_before_loading(tmp_path):
    event = threading.Event()
    event.set()
    with pytest.raises(InferenceCancelled):
        _check_cancel(event)
    with pytest.raises(InferenceCancelled):
        CellGemmaEngine(str(tmp_path)).load(cancel_event=event)


def test_correlation_undefined_for_constant_profiles():
    assert _pearson(np.array([1, 1]), np.array([2, 3])) is None
    assert _pearson(np.array([1, 2, 3]), np.array([2, 4, 6])) == pytest.approx(1)


def test_revision_does_not_invent_local_weight_provenance(tmp_path):
    engine = CellGemmaEngine(str(tmp_path))
    assert engine._revision() == "local-unverified"
    (tmp_path / "manifest.json").write_text(json.dumps({"revision": "pinned-revision"}), encoding="utf-8")
    assert engine._revision() == "pinned-revision"


def test_mismatched_assay_is_explicit(tmp_path):
    engine = CellGemmaEngine(str(tmp_path))
    with pytest.raises(ValueError, match="calibrated"):
        engine.predict({"dataset": "k562", "perturbation": {"kind": "chemical"}})


def test_optional_real_official_decoder_weights_load_exactly():
    """Optional local-asset compatibility check, not a full model prediction."""
    source_dir = Path(__file__).resolve().parents[2] / "research" / "model" / "sources"
    weights = source_dir / "tahoe-decoder.safetensors"
    if not weights.is_file():
        weights = Path(__file__).resolve().parents[1] / "models" / "google-cellgemma-e4b" / "decoders" / "tahoe" / "model.safetensors"
    if not weights.is_file():
        pytest.skip("Official decoder has not been downloaded")
    safetensors = pytest.importorskip("safetensors.torch")
    torch = pytest.importorskip("torch")
    decoder = create_expression_decoder(12, [32, 32, 32]).eval()
    decoder.load_state_dict(safetensors.load_file(str(weights)), strict=True)
    assert sum(p.numel() for p in decoder.parameters()) > 0


@pytest.mark.parametrize("value", ["0 uM", "0.5uM", "5e-1 uM", "1E+2 nM", ".25 μM", "2 µM", "1 mg/mL", "3 ng/ml", "0.1 %", "1 mol/L"])
def test_valid_concentration_formats(value):
    assert validate_concentration(value) == value


@pytest.mark.parametrize("value", ["abc", "NaN uM", "inf nM", "-1 uM", "1e309 uM", "0.5", "1-2 uM", "1 mystery", "5 uM + 1 nM"])
def test_invalid_concentrations_are_rejected(value):
    with pytest.raises(ValueError):
        validate_concentration(value)


def test_partial_gene_panel_warns_even_above_1000_genes(tmp_path):
    genes = [f"GENE{i}" for i in range(1200)]
    means = {f"GENE{i}": 0.0 for i in range(2000)}
    _, _, _, metadata, warnings = CellGemmaEngine(str(tmp_path))._control(
        "tahoe", {"custom_control": {"genes": genes, "values": [1.0] * len(genes)}}, means,
    )
    assert metadata["decoder_gene_coverage"] == pytest.approx(0.6)
    assert metadata["excluded_gene_count"] == 0
    assert any("Partial gene space" in warning and "ranks and counts" in warning for warning in warnings)


def test_observed_target_mismatch_suppresses_metrics_but_keeps_alignment():
    control_profile = {"output_scale": "log1p", "normalization_target_sum": 10000}
    observed_profile = {"output_scale": "log1p", "normalization_target_sum": 1000000, "warnings": ["original import detail"]}
    comparison, warnings = comparison_settings(control_profile, observed_profile)
    assert comparison["comparison_comparable"] is False
    assert comparison["calibration_verified"] is False
    assert "target sums differ" in comparison["comparison_reason"]
    assert any("original import detail" in warning for warning in warnings)
    obs = (["A", "B"], np.array([2.0, 3.0], dtype=np.float32))
    metrics, extra = observed_metrics(["A", "B"], np.array([1.0, 1.0]), np.array([1.5, 1.5]), np.array([2.0, 2.0]), obs, comparison)
    assert metrics["observed_gene_count"] == 2
    assert metrics["comparison_comparable"] is False
    assert "observed_mae" not in metrics
    assert "observed_rmse" not in metrics
    assert "observed_pearson" not in metrics
    assert "observed_pearson_delta" not in metrics
    # Scoring does not delete or change the observation tuples used to build rows.
    assert obs[0] == ["A", "B"]
    np.testing.assert_array_equal(obs[1], [2.0, 3.0])


def test_unknown_observed_calibration_is_labeled_and_allows_conditional_metrics():
    comparison, warnings = comparison_settings(None, {"output_scale": "log1p", "normalization_target_sum": None})
    assert comparison["comparison_comparable"] is True
    assert comparison["calibration_verified"] is False
    assert any("calibration is unverified" in warning for warning in warnings)
    metrics, _ = observed_metrics(["A", "B"], np.array([1.0, 1.0]), np.array([1.5, 1.5]), np.array([2.0, 2.0]), (["A", "B"], np.array([2.0, 3.0])), comparison)
    assert metrics["observed_mae"] == pytest.approx(0.5)
    assert metrics["observed_rmse"] == pytest.approx(0.5 ** 0.5)
    assert metrics["calibration_verified"] is False


def test_matching_target_does_not_certify_assay_calibration():
    profile = {"output_scale": "log1p", "normalization_target_sum": 10000}
    comparison, warnings = comparison_settings(profile, profile)
    assert comparison["comparison_comparable"] is True
    assert comparison["calibration_verified"] is False
    assert warnings


def test_different_output_scale_is_not_comparable():
    comparison, _ = comparison_settings({"output_scale": "log1p"}, {"output_scale": "log2"})
    assert comparison["comparison_comparable"] is False
    assert "output scales differ" in comparison["comparison_reason"]


def test_truncation_warning_distinguishes_short_and_official_budget():
    short = truncation_warning(256)
    official = truncation_warning(8192)
    assert "256-token" in short and "shorter budget" in short
    assert "official 8192-token generation budget" in official
    assert "matches the official evaluation setting" in official
    assert "without an EOS token" in short and "without an EOS token" in official
    assert "shorter budget" not in official and "not equivalent" not in official


def test_observed_no_overlap_does_not_invent_metrics():
    comparison, _ = comparison_settings(None, {})
    metrics, warnings = observed_metrics(["A"], np.array([1.0]), np.array([1.5]), np.array([2.0]), (["OTHER"], np.array([3.0])), comparison)
    assert metrics["observed_gene_count"] == 0
    assert metrics["observed_unmatched_gene_count"] == 1
    assert "observed_mae" not in metrics
    assert warnings
