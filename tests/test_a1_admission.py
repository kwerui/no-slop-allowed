"""A1: CR-019 evaluator fingerprint, AG-006/CR-006/CR-031 config admission, conservative exposure (§16)."""
import json
from pathlib import Path

import pytest

from core import admission, analyzers, evaluation
from core.admission import (AdmissionError, admit_creative_config, admit_live, evaluator_fingerprint,
                            exposure_bound, mandatory_inventory, verify_admitted)
from core.config import ExecutionConfig
from core.schemas import Plan

PLAN = Plan.model_validate(json.loads(Path("fixtures/plan.json").read_text(encoding="utf-8")))


def test_fingerprint_names_the_actual_evaluator_configuration():
    fp = evaluator_fingerprint()
    cfg = fp["configuration"]
    assert cfg["evaluator_version"] == evaluation.EVALUATOR_VERSION
    assert cfg["analyzers"]["vlm"]["model"] == analyzers.VLM_MODEL
    assert cfg["analyzers"]["ocr"]["endpoint"] == analyzers.OCR_ENDPOINT
    assert cfg["thresholds"]["duration_tolerance_s"] == evaluation.DURATION_TOLERANCE_S
    assert cfg["policy"]["accept_at"] > 0 and cfg["confidence_calibration"] == "heuristic_uncalibrated"
    assert all(cfg["checker_module_sha256"].values())
    assert len(fp["fingerprint"]) == 64 and evaluator_fingerprint()["fingerprint"] == fp["fingerprint"]


def test_fingerprint_changes_when_a_threshold_or_model_changes(monkeypatch):
    before = evaluator_fingerprint()["fingerprint"]
    monkeypatch.setattr(evaluation, "DURATION_TOLERANCE_S", evaluation.DURATION_TOLERANCE_S * 2)
    after_threshold = evaluator_fingerprint()["fingerprint"]
    monkeypatch.setattr(analyzers, "VLM_MODEL", "other/model")
    assert len({before, after_threshold, evaluator_fingerprint()["fingerprint"]}) == 3


def test_mandatory_inventory_binds_plan_and_evaluator(monkeypatch):
    a = mandatory_inventory(PLAN)
    assert a["expected"] and a["requirements"] and a["evaluator_fingerprint"] == evaluator_fingerprint()["fingerprint"]
    changed = PLAN.model_copy(update={"duration_s": PLAN.duration_s + 1})
    assert mandatory_inventory(changed)["inventory_fingerprint"] != a["inventory_fingerprint"]
    monkeypatch.setattr(analyzers, "VLM_MODEL", "other/model")
    assert mandatory_inventory(PLAN)["inventory_fingerprint"] != a["inventory_fingerprint"]


def _cfg(tmp_path, data):
    p = tmp_path / "creative.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_config_admission_records_bytes_and_never_fills_in_prices(tmp_path):
    p = _cfg(tmp_path, {"pricing": {
        "kling": {"usd": 0.35, "endpoint": "fal-ai/kling", "unit": "clip", "source": "fal pricing page 2026-11-30"},
        "veo": {"endpoint": "fal-ai/veo", "unit": "second"}}})
    rec = admit_creative_config(p)
    assert rec["sha256"] and rec["prices"]["kling"]["usd"] == 0.35
    assert "veo" not in rec["prices"] and "no finite non-negative usd" in rec["unverified_prices"]["veo"]
    assert "missing source" in rec["unverified_prices"]["veo"] and rec["live_pricing_complete"] is False
    verify_admitted(p, rec["sha256"])
    p.write_text(json.dumps({"pricing": {}}), encoding="utf-8")
    with pytest.raises(AdmissionError, match="changed after admission"):
        verify_admitted(p, rec["sha256"])


@pytest.mark.parametrize("content", ["[1]", "not json", "x" * (admission.MAX_CONFIG_BYTES + 1)])
def test_config_admission_rejects_malformed_configuration(tmp_path, content):
    p = tmp_path / "c.json"
    p.write_text(content, encoding="utf-8")
    with pytest.raises(AdmissionError):
        admit_creative_config(p)


def test_exposure_counts_uploads_evaluation_subrequests_and_retries():
    ex = exposure_bound([
        {"kind": "generation", "route": "kling", "count": 3, "usd_each": 0.35},
        {"kind": "upload", "route": "fal-storage", "count": 2, "usd_each": 0.0},
        {"kind": "evaluation", "route": "vlm", "count": 3, "subrequests": 4, "usd_each": 0.002},
    ], max_attempts=2)
    assert ex["requests_bound"] == 3 * 2 + 2 * 2 + 3 * 4 * 2
    assert ex["usd_bound"] == pytest.approx(0.35 * 6 + 0.002 * 24)
    assert ex["live_admissible"] is True


def test_unknown_price_makes_exposure_unknown_and_blocks_live():
    ex = exposure_bound([{"kind": "generation", "route": "kling", "count": 1, "usd_each": 0.35},
                         {"kind": "generation", "route": "veo", "count": 1}])
    assert ex["usd_bound"] is None and ex["unknown_price_routes"] == ["generation:veo"]
    cfg = ExecutionConfig(paid_authorized=True, max_spend_usd=100.0, max_requests=100)
    verdict = admit_live(ex, cfg)
    assert not verdict["admitted"] and any("unknown financial exposure" in r for r in verdict["reasons"])


def test_admitted_prices_feed_exposure_and_live_admission_checks_caps(tmp_path):
    rec = admit_creative_config(_cfg(tmp_path, {"pricing": {
        "kling": {"usd": 0.35, "endpoint": "fal-ai/kling", "unit": "clip", "source": "doc"}}}))
    ex = exposure_bound([{"kind": "generation", "route": "kling", "count": 4}], prices=rec["prices"])
    assert ex["usd_bound"] == pytest.approx(1.4)
    assert admit_live(ex, ExecutionConfig(paid_authorized=True, max_spend_usd=2.0, max_requests=4))["admitted"]
    assert not admit_live(ex, ExecutionConfig(paid_authorized=True, max_spend_usd=1.0, max_requests=4))["admitted"]
    assert not admit_live(ex, ExecutionConfig(paid_authorized=True, max_spend_usd=2.0, max_requests=3))["admitted"]
    assert not admit_live(ex, ExecutionConfig())["admitted"]


@pytest.mark.parametrize("item", [{"kind": "nope"}, {"kind": "upload", "count": -1}, {"kind": "upload", "count": True},
                                  {"kind": "retry", "count": 1}])
def test_exposure_rejects_malformed_items(item):
    with pytest.raises(AdmissionError):
        exposure_bound([item])
