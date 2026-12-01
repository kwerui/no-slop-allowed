"""W4 semantic repair lifecycle: immutable child (SEM-003), edit vs protect (SEM-004), exact mask binding
(SEM-005), no aliasing (SEM-009), exact video length (SEM-012), no repeated masks (SEM-013), read-only
masks (SEM-015), strict RLE (SEM-016), editable = target AND NOT protected (SEM-020). Offline only."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from core.fileops import SourceAliasError, sha256_file
from core.schemas import Brief, Candidate, MediaAsset, NextAction, Plan, SemanticReport, Shot
from semantic.apply import _frames, apply
from semantic.demo import _ffmpeg, run_demo
from semantic.models import MaskBinding, MaskSequence, SemanticLayer, decode_uncompressed_rle
from semantic.repair import bind_to_source, load_layers, repair, serialize_layers
from semantic.targeted import quad_masks_for_edit


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return run_demo(tmp_path_factory.mktemp("demo"))


def _layer(demo, name="product"):
    return SemanticLayer(name, name, MaskSequence(name, np.load(demo["masks"])), locked=True)


def _parent(src, **kw):
    return Candidate(candidate_id="parent", brief_id="b", plan_id="p", asset_uri=str(src), **kw)


# ── SEM-003 ──────────────────────────────────────────────────────────────────────────────────────
def test_child_keeps_lineage_and_drops_stale_measurements(demo, tmp_path):
    src = tmp_path / "src.mp4"
    shutil.copy(demo["original_video"], src)
    asset = MediaAsset(shot_id="s1", stage="motion", uri="s1.mp4", actual_media_type="video", sha256="a" * 64)
    parent = _parent(src, assets=[asset], attempt_ids=["att1"], fal_request_ids=["req1"], degraded=["s2:x"],
                     cost_usd=0.5, params={"render": {"qc": 1}, "evaluation": {"verdict": "PASS"},
                                           "clip_reports": [1]})
    before = parent.model_dump()
    child = apply(candidate=parent, workdir=tmp_path, layers=[_layer(demo)], background_asset_uri=demo["edited_video"])
    assert parent.model_dump() == before                                  # parent untouched
    assert child.parent_id == "parent" and child.round == 1 and child.sha256 == sha256_file(child.asset_uri)
    assert [a.asset_id for a in child.assets] == [asset.asset_id] and child.assets[0].sha256 == "a" * 64
    assert child.attempt_ids == ["att1"] and child.fal_request_ids == ["req1"] and child.degraded == ["s2:x"]
    assert child.cost_usd == 0.5 and child.params["render"] == {"qc": 1}
    assert "evaluation" not in child.params and "clip_reports" not in child.params
    der = child.params["derivation"]
    assert der["operation"] == "semantic.background_composite" and der["parent_sha256"] == sha256_file(src)
    assert der["scope"]["edit"] == "background" and der["scope"]["protected"] == ["product"]


# ── SEM-009 ──────────────────────────────────────────────────────────────────────────────────────
def test_output_aliasing_the_source_is_refused(demo, tmp_path):
    out_dir = tmp_path / "semantic"
    out_dir.mkdir()
    src = out_dir / "parent-r1.mp4"                                     # exactly where apply would write
    shutil.copy(demo["original_video"], src)
    before = src.read_bytes()
    with pytest.raises(SourceAliasError):
        apply(candidate=_parent(src), workdir=tmp_path, layers=[_layer(demo)], background_asset_uri=demo["edited_video"])
    assert src.read_bytes() == before


# ── SEM-012 ──────────────────────────────────────────────────────────────────────────────────────
def test_short_audio_does_not_shorten_the_video(demo, tmp_path):
    src = tmp_path / "short-audio.mp4"
    subprocess.run([_ffmpeg(), "-y", "-i", str(demo["original_video"]), "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=16000:duration=0.3", "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", str(src)], check=True, capture_output=True, timeout=60)
    child = apply(candidate=_parent(src), workdir=tmp_path, layers=[_layer(demo)],
                  background_asset_uri=demo["edited_video"])
    src_frames, _ = _frames(src)
    out_frames, _ = _frames(Path(child.asset_uri))
    assert len(out_frames) == len(src_frames)
    assert child.params["media_verification"]["audio_preserved"] is True


# ── SEM-005 ──────────────────────────────────────────────────────────────────────────────────────
def _repair_inputs(demo, tmp_path, *, source=None, bind=True, must_keep=("product",), targets=("background",)):
    src = tmp_path / "src.mp4"
    shutil.copy(demo["original_video"], src)
    uri = serialize_layers([_layer(demo)], tmp_path / "layers", source=(source or src) if bind else None)
    cand = Candidate(candidate_id="c", brief_id="b", plan_id="p", asset_uri=str(src),
                     params={"semantic_repair": {"layers_uri": uri, "background_asset_uri": demo["edited_video"]}})
    plan = Plan(plan_id="p", brief_id="b", concept="c", format="f", duration_s=1, must_keep=list(must_keep),
                shots=[Shot(shot_id="s1", duration_s=1, description="d")])
    return dict(candidate=cand, plan=plan, report=SemanticReport(candidate_id="c", reference_id="r", brief_coverage=1),
                action=NextAction(route_to="semantic", targets=list(targets), instructions="bg only"),
                brief=Brief(brief_id="b", path="b.md", title="b", text="t"), workdir=tmp_path), uri


def test_masks_bound_to_other_bytes_with_same_dimensions_are_rejected(demo, tmp_path):
    other = tmp_path / "other.mp4"                                     # same size/fps/frames, other bytes
    subprocess.run([_ffmpeg(), "-y", "-i", str(demo["original_video"]), "-vf", "hue=h=40", "-c:v", "libx264rgb",
                    "-crf", "0", str(other)], check=True, capture_output=True, timeout=60)
    kw, _ = _repair_inputs(demo, tmp_path, source=other)
    with pytest.raises(ValueError, match="not bound to this video"):
        repair(**kw)


def test_unbound_masks_are_rejected_by_core_repair(demo, tmp_path):
    kw, _ = _repair_inputs(demo, tmp_path, bind=False)
    with pytest.raises(ValueError, match="not bound to the source video"):
        repair(**kw)


def test_tampered_mask_asset_is_rejected(demo, tmp_path):
    _, uri = _repair_inputs(demo, tmp_path)
    import json
    npy = Path(json.loads(Path(uri).read_text())["layers"][0]["masks_uri"])
    m = np.load(npy)
    m[0, 0, 0] = ~m[0, 0, 0]
    np.save(npy, m)
    with pytest.raises(ValueError, match="mask_sha256 mismatch"):
        load_layers(uri)


def test_bound_masks_repair_succeeds(demo, tmp_path):
    kw, _ = _repair_inputs(demo, tmp_path)
    child = repair(**kw)
    assert child.parent_id == "c" and child.params["derivation"]["scope"]["edit"] == "background"


# ── SEM-004 ──────────────────────────────────────────────────────────────────────────────────────
def test_edit_target_is_never_locked_as_protection(demo, tmp_path):
    kw, _ = _repair_inputs(demo, tmp_path, targets=("product",))        # "fix the product" (wrong hero)
    with pytest.raises(ValueError, match="would be locked as protected"):
        repair(**kw)
    kw, _ = _repair_inputs(demo, tmp_path, targets=("logo",))
    with pytest.raises(ValueError, match="unsupported edit targets"):
        repair(**kw)


# ── SEM-013 / SEM-015 / SEM-016 ──────────────────────────────────────────────────────────────────
def test_missing_mask_frame_is_an_error_not_a_repeat():
    seq = MaskSequence("t", [np.ones((2, 2), bool)])
    with pytest.raises(IndexError):
        seq.frame(1)
    from semantic.compositor import replace_background
    layer = SemanticLayer("t", "t", seq, locked=True)
    f = np.zeros((2, 2, 3), np.uint8)
    with pytest.raises(IndexError):
        replace_background(f, f, [layer], frame_index=3)


def test_stored_masks_are_private_and_read_only():
    a = np.zeros((2, 2), bool)
    seq = MaskSequence("t", [a])
    a[0, 0] = True
    assert not seq.frame(0).any()
    with pytest.raises(ValueError):
        seq.frame(0)[0, 0] = True


@pytest.mark.parametrize("rle", ["1.5 2.5", "-1 5", "1 2 x", [True, 3], [1.5, 2.5], "5"])
def test_invalid_rle_is_rejected(rle):
    with pytest.raises(ValueError):
        decode_uncompressed_rle(rle, 2, 2)


def test_binding_must_match_mask_shape():
    with pytest.raises(ValueError):
        MaskSequence("t", [np.zeros((2, 2), bool)], MaskBinding("h", width=3, height=2, fps=1, frame_count=1))


# ── SEM-020 ──────────────────────────────────────────────────────────────────────────────────────
def test_editable_is_target_and_not_protected():
    protect = SemanticLayer("p", "p", MaskSequence("p", [np.array([[1, 1], [0, 0]], bool)]), locked=True)
    target = SemanticLayer("t", "t", MaskSequence("t", [np.array([[0, 1], [0, 1]], bool)]))
    q = quad_masks_for_edit([protect], 1, (2, 2), [target])[0]
    assert q.tolist() == [[255, 255], [255, 0]]                          # only target minus protected is 0
    with pytest.raises(ValueError):
        quad_masks_for_edit([protect], 1, (2, 2))                         # no implicit "everything unlocked"
    assert quad_masks_for_edit([protect], 1, (2, 2), whole_background=True)[0].tolist() == [[255, 255], [0, 0]]


def test_bind_to_source_records_exact_video(demo, tmp_path):
    src = tmp_path / "s.mp4"
    shutil.copy(demo["original_video"], src)
    (layer,) = bind_to_source([_layer(demo)], src)
    b = layer.masks.binding
    assert b.source_sha256 == sha256_file(src) and b.frame_count == layer.masks.frame_count
