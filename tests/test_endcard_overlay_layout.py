"""LV run4 final technical QC: text_no_unintended_collisions on the a_s3 title card. The compiled plan put both
concurrent overlays (brand + exact factual line) at the default y_fraction 0.5. The renderer rightly keeps explicit
placements and QC rightly fails them (test_ren_new_008), so the fix is an audited layout-only plan amendment.
The aborted run also left one VLM request `unknown`; the launcher settles it at launch instead of refusing."""
from types import SimpleNamespace

import pytest

from creative import _font
from creative.experiments.resume_edited_cut import EditedResume, apply_overlay_layout
from rendering import render_storyboard

COPY = ["Louis Vuitton", "A French fashion house founded in Paris in 1854 as a trunk maker."]
LAYOUT = {"shot_id": "a_s3", "y_fractions": {"a_s3:o1": .34, "a_s3:o2": .63}, "justification": "separate slots"}


def _plan():
    concept = {"shot_id": "a_s3", "overlays": [{"text": t, "role": r} for t, r in zip(COPY, ("brand", "factual"))]}
    return {"shots": [{"shot_id": "a_s3", "modality": "title_card", "overlays": [
        {"overlay_id": f"a_s3:o{i+1}", "text": t, "start_s": 0.0, "end_s": 4.0, "size_scale": 1.0, "y_fraction": .5}
        for i, t in enumerate(COPY)]}], "creative_planning": {"shot_amendments": [],
        "selected_concept": {"shots": [concept]}, "shots": [{**concept, "instructions": {}}]}}


def test_planning_metadata_is_amended_with_the_typed_plan(monkeypatch):
    import creative.planning as planning
    monkeypatch.setattr(planning, "compile_instructions",
                        lambda concept, shot: {"overlays": [o["y_fraction"] for o in shot["overlays"]]})
    data = _plan()
    apply_overlay_layout(data, LAYOUT)
    cp = data["creative_planning"]
    assert [o["y_fraction"] for o in cp["selected_concept"]["shots"][0]["overlays"]] == [.34, .63]
    assert cp["shots"][0]["instructions"] == {"overlays": [.34, .63]}   # recompiled, as the launch gate does


def test_layout_amendment_changes_only_placement_and_is_recorded(monkeypatch):
    import creative.planning as planning
    monkeypatch.setattr(planning, "compile_instructions", lambda concept, shot: {})
    data = _plan()
    apply_overlay_layout(data, LAYOUT)
    overlays = data["shots"][0]["overlays"]
    assert [o["y_fraction"] for o in overlays] == [.34, .63]
    assert [(o["text"], o["start_s"], o["end_s"], o["size_scale"]) for o in overlays] == [
        (t, 0.0, 4.0, 1.0) for t in COPY]
    record, = data["creative_planning"]["shot_amendments"]
    assert record["kind"] == "overlay_layout" and record["before"] == {"a_s3:o1": .5, "a_s3:o2": .5}
    with pytest.raises(ValueError, match="already amended"):
        apply_overlay_layout(data, LAYOUT)


@pytest.mark.parametrize("bad", [{"y_fractions": {"a_s3:o1": .5, "a_s3:o2": .5}}, {"y_fractions": {"a_s3:o1": .34}},
                                 {"y_fractions": {"a_s3:o1": .05, "a_s3:o2": .63}}, {"justification": " "},
                                 {"shot_id": "a_s2"}])
def test_layout_amendment_refuses_shared_missing_unbounded_unjustified_or_foreign_slots(bad):
    data = _plan()
    with pytest.raises(ValueError):
        apply_overlay_layout(data, {**LAYOUT, **bad})


def test_separated_title_card_passes_technical_text_qc(tmp_path):
    layers = [{"text": t, "start_s": 0, "end_s": 1, "y_fraction": y} for t, y in zip(COPY, (.34, .63))]
    result = render_storyboard(storyboard={"output": {"width": 320, "height": 180, "fps": "12/1"},
        "shots": [{"shot_id": "a_s3", "duration_s": 1, "end_card": True, "text_layers": layers}],
        "audio": {"on_missing": "none"}}, assets={"schema": "0.1", "assets": []}, assets_base_dir=tmp_path,
        out_dir=tmp_path / "render", timeout_s=30, typography={"font_file": _font(), "box_opacity": 0,
                                                               "title_safe": .8})
    assert result.qc["technical_pass"] is True


def _gateway(*states):
    return SimpleNamespace(attempts=[SimpleNamespace(attempt_id=f"a{i}", state=s, provider_request_id="r",
                                                     operation="eval.vlm", cost_at_risk_usd=.017)
                                     for i, s in enumerate(states)])


def test_unsettled_requests_refuse_launch_except_an_unknown_listed_for_settlement():
    quote = EditedResume.quote
    with pytest.raises(ValueError, match="Resolve unsettled"):
        quote(None, None, None, None, None, _gateway("unknown"))
    with pytest.raises(ValueError, match="Resolve unsettled"):
        quote(None, None, None, None, None, _gateway("unknown", "submitted"), settle_at_launch=True)
    with pytest.raises(Exception) as past_guard:           # proceeds to route selection (plan is a stub here)
        quote(None, None, None, None, None, _gateway("unknown", "succeeded"), settle_at_launch=True)
    assert "Resolve unsettled" not in str(past_guard.value)
