"""A3: a deliberate final-cut remeasure gets its own deterministic request identity; ordinary replay is unchanged."""
from types import SimpleNamespace

from core.providers import SyncGateway, default_logical_id, fresh_measurement


def gateway():
    seen = []
    sync = object.__new__(SyncGateway)
    sync.ctx = SimpleNamespace(run_id="run_1",
                               gateway=SimpleNamespace(call=lambda endpoint, arguments, **kw: seen.append(kw)))
    sync._run = lambda make: make()
    return sync, seen


def test_remeasure_identity_is_distinct_deterministic_and_scoped():
    sync, seen = gateway()
    args = {"image_url": "u"}
    sync.call("fal-ai/x", args, operation="eval.vlm")                      # ordinary: gateway derives the id
    with fresh_measurement("cand_1:1"):
        sync.call("fal-ai/x", args, operation="eval.vlm")
        sync.call("fal-ai/x", args, operation="eval.vlm")                  # restart/repeat: same identity
        sync.call("fal-ai/x", args, operation="eval.vlm", logical_id="explicit")
    with fresh_measurement("cand_1:2"):
        sync.call("fal-ai/x", args, operation="eval.vlm")
    sync.call("fal-ai/x", args, operation="eval.vlm")
    ids = [kw.get("logical_id") for kw in seen]
    assert ids[0] is None and ids[5] is None                               # replay path untouched
    assert ids[1] == ids[2] == default_logical_id("run_1", "eval.vlm:remeasure:cand_1:1", "fal-ai/x", args)
    assert ids[1] != default_logical_id("run_1", "eval.vlm", "fal-ai/x", args)
    assert ids[3] == "explicit" and ids[4] not in (ids[1], None)


def test_ocr_cache_is_bypassed_only_inside_a_fresh_measurement(tmp_path, monkeypatch):
    import textcheck
    png = tmp_path / "f.png"
    png.write_bytes(b"frame")
    calls = []
    monkeypatch.setattr(textcheck, "_ocr", lambda p, deadline=None: calls.append(p) or ("0", "fal"))
    monkeypatch.setattr(textcheck, "_OCR_CACHE", {})
    textcheck._ocr_cached(png)
    textcheck._ocr_cached(png)
    assert len(calls) == 1
    with fresh_measurement("cand_1:1"):
        textcheck._ocr_cached(png)
        textcheck._ocr_cached(png)
    assert len(calls) == 2


# ── C2: patience recognizes resolved blockers when the score cannot move ─────────────────────────────────
def _entry(*blocking):
    from core.pipeline import Entry
    from core.schemas import Candidate, CheckResult, EvaluationReport
    e = Entry(Candidate(brief_id="b", plan_id="p", asset_uri="x.mp4"))
    e.evaluation = EvaluationReport(kind="advertisement", subject_uri="x", checks=[
        CheckResult(check_id=c, family="text", state="FAIL", mandatory=True) for c in blocking])
    return e


def test_blocker_resolution_is_progress_even_at_equal_score():
    from core.pipeline import blockers_resolved
    assert blockers_resolved([_entry("a", "b"), _entry("a")])               # one resolved, none new
    assert not blockers_resolved([_entry("a"), _entry("a")])                # nothing resolved
    assert not blockers_resolved([_entry("a", "b"), _entry("a", "c")])      # traded one blocker for another
    assert not blockers_resolved([_entry("a")])
    assert not blockers_resolved([_entry(), _entry()])


# ── C4: an undeliverable OCR sample plan is refused before media spend ─────────────────────────────────
def test_plan_whose_mandatory_ocr_exceeds_the_cap_is_refused_before_spend(monkeypatch):
    import pytest
    from core.schemas import OverlaySpec, Plan, Shot
    from creative.route_selection import require_deliverable_ocr
    shots = [Shot(shot_id=f"s{i}", duration_s=2, description="d", modality="generated_video",
                  motion_requirement="camera", camera="push in",
                  overlays=[OverlaySpec(overlay_id="o", text=f"Line {i}")]) for i in range(3)]
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=6, shots=shots)
    monkeypatch.setenv("SLON_MAX_OCR_FRAMES", "9")      # 3 overlays x 3 samples: exactly admitted
    require_deliverable_ocr(plan)
    monkeypatch.setenv("SLON_MAX_OCR_FRAMES", "8")
    with pytest.raises(ValueError, match="mandatory OCR frames"):
        require_deliverable_ocr(plan)
