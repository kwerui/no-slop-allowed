"""Progression measured on real encoded and decoded video: synthetic, deterministic footage from
tests/progression_fixtures.py.

No semantic model is involved. Event intervals used in the retiming case are given as inputs, and the mocked
semantics live in test_temporal_events_mocked.py.

Scenario numbers follow the task:
1. static scene with music
2. static camera with meaningful subject action
3. three sequential stages of one action
5. missing intermediate action
6. repetitive zoom and flickering
7. deliberate cinematic hold
8. retimed footage with correct event mapping
"""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import progression_fixtures as F  # noqa: E402

from core.progression import MAX_STATIC_S, boundaries, event_map, measure_video, planned_holds, to_output  # noqa: E402


@pytest.fixture(scope="module")
def footage(tmp_path_factory):
    d = tmp_path_factory.mktemp("progression")
    return {"static": F.static_scene(d / "static.mp4"), "subject": F.subject_action(d / "subject.mp4"),
            "stages": F.three_stages(d / "stages.mp4"), "missing": F.missing_intermediate(d / "missing.mp4"),
            "zoom": F.zoom_and_flicker(d / "zoom.mp4"), "hold": F.hold_then_action(d / "hold.mp4"), "dir": d}


def test_1_static_scene_with_music_has_no_progression(footage):
    r = measure_video(footage["static"])
    assert r["state"] == "FAIL" and r["confirmed_dead_zones"][0]["interval_s"] == [0.0, 4.0]
    assert r["frame_label_counts"]["progress"] == 0                    # audio never counts


def test_2_static_camera_with_subject_action_progresses_without_a_cut(footage):
    r = measure_video(footage["subject"])
    assert r["state"] == "PASS" and r["longest_without_verified_progression_s"] <= MAX_STATIC_S
    assert not any(l["cut"] for l in r["labels"])
    cams = [abs(l["camera"][0]) for l in r["labels"] if l["camera"]]
    assert max(cams) < 0.004                                           # the camera really is static


def test_3_three_stages_of_one_action_progress_throughout(footage):
    r = measure_video(footage["stages"])
    assert r["state"] == "PASS" and r["confirmed_dead_zones"] == []
    assert r["longest_without_verified_progression_s"] <= MAX_STATIC_S


def test_5_missing_intermediate_action_leaves_a_confirmed_dead_zone(footage):
    r = measure_video(footage["missing"])
    assert r["state"] == "FAIL"
    (dead,) = r["confirmed_dead_zones"]
    assert dead["interval_s"][0] == pytest.approx(1.5, abs=0.15) and dead["interval_s"][1] == pytest.approx(3.5, abs=0.15)
    assert r["uncertain_intervals"], "the ambiguous edge of the reveal is reported separately, not as dead"


def test_6_repetitive_zoom_and_flicker_are_not_progression(footage):
    r = measure_video(footage["zoom"])
    assert r["state"] == "FAIL" and r["frame_label_counts"]["progress"] == 0
    assert any(l["oscillating"] for l in r["labels"])


def test_7_deliberate_cinematic_hold_is_allowed_only_when_justified(footage):
    bare = measure_video(footage["hold"])
    assert bare["state"] == "FAIL" and bare["confirmed_dead_zones"][0]["interval_s"] == [0.0, 2.0]
    held = measure_video(footage["hold"], holds=[{"start_s": 0.0, "end_s": 2.0, "reason": "anticipation"}])
    assert held["state"] == "PASS" and held["justified_holds"][0]["reason"] == "anticipation"


def _concat(a: Path, b: Path, b_in: float, b_dur: float, a_dur: float, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(a), "-i", str(b), "-filter_complex",
                    f"[0:v]trim=0:{a_dur},setpts=PTS-STARTPTS[x];[1:v]trim={b_in}:{b_in + b_dur},setpts=PTS-STARTPTS[y];"
                    "[x][y]concat=n=2:v=1[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


def test_8_retimed_footage_maps_events_to_actual_output_time(footage):
    # Edit: shot a = 1.5 s of subject action; shot b = the stages clip trimmed in at 1.0 s for 3.0 s (rhythm edit).
    other = F.subject_action(footage["dir"] / "other_scene.mp4", dur=2.0, scene_seed=11)
    out = _concat(other, footage["stages"], 1.0, 3.0, 1.5, footage["dir"] / "edited.mp4")
    timeline = {"fps": "24/1", "video_track": [
        {"shot_id": "a", "kind": "video", "timeline_in": 0, "duration_ticks": 36, "source_in_ticks": 0,
         "source_used_ticks": 36, "freeze_tail_ticks": 0},
        {"shot_id": "b", "kind": "video", "timeline_in": 36, "duration_ticks": 72, "source_in_ticks": 24,
         "source_used_ticks": 72, "freeze_tail_ticks": 0}]}
    plan_shots = [{"shot_id": "a", "duration_s": 2.0},
                  {"shot_id": "b", "duration_s": 4.5, "action_stages": [
                      {"stage_id": "approach", "start_s": 0, "end_s": 1.5, "event": "camera approaches the clasp"},
                      {"stage_id": "open", "start_s": 1.5, "end_s": 3.0, "event": "a hand opens the clasp"},
                      {"stage_id": "reveal", "start_s": 3.0, "end_s": 4.5, "event": "the interior is revealed"}]}]
    clip = {"b": [{"check_id": f"event:b:{s}", "state": "PASS", "observed": {"observed_interval_s": iv}}
                  for s, iv in (("approach", [0.4, 1.3]), ("open", [1.6, 2.9]), ("reveal", [3.1, 4.4]))]}
    rows = {r["stage_id"]: r for r in event_map(plan_shots, timeline, clip)}
    # original plan put 'open' at 3.5-5.0 s of the film; the edit actually shows it at 2.1-3.4 s
    assert rows["open"]["original_plan_output_interval_s"] == [3.5, 5.0]
    assert rows["open"]["effective_output_interval_s"] == [2.1, 3.4] and rows["open"]["trimmed"] == "none"
    assert rows["approach"]["effective_output_interval_s"] == [1.5, 1.8] and rows["approach"]["trimmed"] == "partial"
    assert rows["reveal"]["effective_output_interval_s"] == [3.6, 4.5] and rows["reveal"]["trimmed"] == "partial"
    assert to_output({"out_in_s": 1.5, "source_in_s": 1.0, "source_used_s": 3.0, "speed": 1.0}, 0.0, 0.8)["trimmed"] == "all"
    # the measured output: the planned boundary at 1.5 s is a motivated cut; the same cut unplanned is uncertain
    planned = measure_video(out, boundaries_s=boundaries(timeline))
    assert planned["state"] == "PASS" and any(l["cut"] == "motivated" for l in planned["labels"])
    unplanned = measure_video(out)                    # no boundary: this soft scene change is not credited as a cut
    assert not any(l["cut"] == "motivated" for l in unplanned["labels"])
    assert planned_holds(plan_shots, timeline) == []
