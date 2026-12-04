from core.vlm_contract import VLM_MODEL
import hashlib
import subprocess
from pathlib import Path

import numpy as np
import pytest

from core.schemas import Brief, Candidate, Plan, Shot
from core import policy as pol
from core.schemas import VisualCheck, VisualReport
from semantic.core_adapter import MeasurementUnavailable, measure
from semantic.demo import _ffmpeg, run_demo
from semantic.models import SemanticLayer
from semantic.apply import _decoded_audio, _frames, apply


def test_measure_refuses_prompt_overlap_when_video_has_no_multimodal_evidence(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    candidate = Candidate(
        candidate_id="cand_semantic", brief_id="brief-1", plan_id="plan-1",
        asset_uri=demo["edited_video"], prompt="yellow product bottle",
    )
    plan = Plan(
        plan_id="plan-1", brief_id="brief-1", concept="show the yellow product",
        format="short product film", duration_s=1.0, must_keep=["yellow product"],
        shots=[Shot(shot_id="s1", duration_s=1.0, description="yellow product")],
    )
    brief = Brief(brief_id="brief-1", path="brief.md", title="Product", text="Show the yellow product")

    with pytest.raises(MeasurementUnavailable, match="brief coverage"):
        measure(candidate=candidate, plan=plan, brief=brief, workdir=tmp_path)


def test_measure_uses_frame_bound_multimodal_evidence_and_real_mask_pixels(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    parent = Candidate(candidate_id="cand_parent", brief_id="brief-1", plan_id="plan-1", asset_uri=demo["original_video"])
    candidate = Candidate(candidate_id="cand_child", brief_id="brief-1", plan_id="plan-1", asset_uri=demo["edited_video"])
    masks = np.load(demo["masks"])
    layer = SemanticLayer("product", "yellow product", __import__("semantic").MaskSequence("product", masks), locked=True)
    plan = Plan(plan_id="plan-1", brief_id="brief-1", concept="show the yellow product", format="short product film",
                duration_s=1.0, must_keep=["yellow product"], shots=[Shot(shot_id="s1", duration_s=1.0, description="yellow product")])
    brief = Brief(brief_id="brief-1", path="brief.md", title="Product", text="Show the yellow product")

    report = measure(
        candidate=candidate, parent=parent, plan=plan, brief=brief, workdir=tmp_path, layers=[layer],
        multimodal_analysis={
            "source_sha256": hashlib.sha256(Path(candidate.asset_uri).read_bytes()).hexdigest(),
            "coverage": 0.8,
            "evidence": "frame 0 and frame 8 identify a yellow product bottle",
            "creative_sampled_frames": [{"frame_index": 0}, {"frame_index": 8}],
            "frame_observations": [{"frame_index": 0, "labels": ["yellow product bottle"]}, {"frame_index": 8, "labels": ["yellow product bottle"]}],
        },
    )

    assert report.candidate_id == candidate.candidate_id
    assert report.producer == "semantic"
    assert report.brief_coverage == 0.8
    assert report.preservation[0].status == "kept"
    assert report.preservation[0].score == 1.0
    assert any(call.tool == "semantic.preservation_pixels" for call in report.tool_calls)


def test_measure_invokes_vlm_on_sampled_frames_and_records_call(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    candidate = Candidate(candidate_id="cand", brief_id="b", plan_id="p", asset_uri=demo["edited_video"])
    plan = Plan(plan_id="p", brief_id="b", concept="product", format="film", duration_s=1, must_keep=[], shots=[])
    brief = Brief(brief_id="b", path="brief", title="brief", text="show product")
    class FakeFal:
        def upload_file(self, path): assert Path(path).is_file(); return "uploaded:frames.jpg"
        def subscribe(self, endpoint, arguments):
            assert endpoint == "openrouter/router/vision"
            return {"output": {"coverage": 0.75, "engagement": 0.6, "evidence": "product visible", "frame_observations": [{"frame_index": 0, "labels": ["product"]}]}, "cost_usd": 0.01}
    report = measure(candidate=candidate, plan=plan, brief=brief, workdir=tmp_path, multimodal_client=FakeFal())
    call = next(call for call in report.tool_calls if call.tool == "openrouter/router/vision")
    assert call.arguments["model"] == VLM_MODEL
    assert call.duration_ms is not None and call.cost_usd == 0.01


def test_measure_returns_evidence_bound_shot_level_creative_findings_from_one_vlm_call(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    candidate = Candidate(candidate_id="cand", brief_id="b", plan_id="p", asset_uri=demo["edited_video"])
    plan = Plan(
        plan_id="p", brief_id="b", concept="a calm product reveal", format="film", duration_s=1,
        must_keep=["product bottle"],
        shots=[
            Shot(shot_id="s1", duration_s=0.5, description="Establish the product setting"),
            Shot(shot_id="s2", duration_s=0.5, description="Reveal the product bottle"),
        ],
    )
    brief = Brief(brief_id="b", path="brief", title="brief", text="A premium product film")

    class FakeFal:
        def upload_file(self, path):
            assert Path(path).is_file()
            return "uploaded:frames.jpg"

        def subscribe(self, endpoint, arguments):
            self.arguments = arguments
            import json
            assert "sampled_frames" not in arguments
            self.samples = json.JSONDecoder().raw_decode(arguments["prompt"].split("sampled_frames: ", 1)[1])[0]
            sample = next(item for item in self.samples if item["shot_id"] == "s2" and item["phase"] == "mid")
            return {
                "output": {
                    "coverage": 0.8,
                    "engagement": 0.7,
                    "evidence": "The product bottle is visible in the planned reveal.",
                    "frame_observations": [{"frame_index": sample["frame_index"], "labels": ["product bottle"]}],
                    "creative_findings": [{
                        "shot_id": "s2",
                        "timestamp_seconds": sample["timestamp_seconds"],
                        "category": "generic_stock_imagery",
                        "severity": "warn",
                        "confidence": 0.91,
                        "evidence": "The stock white cyclorama makes the bottle feel interchangeable.",
                        "suggested_correction": "Use the warm material backdrop established in s1 behind the bottle.",
                        "must_remain_unchanged": ["product bottle", "logo placement"],
                    }],
                },
                "cost_usd": 0.01,
            }

    client = FakeFal()
    report = measure(candidate=candidate, plan=plan, brief=brief, workdir=tmp_path, multimodal_client=client)

    assert {sample["shot_id"] for sample in client.samples} == {"s1", "s2"}
    assert len(client.samples) == 6
    expected_sample = next(item for item in client.samples if item["shot_id"] == "s2" and item["phase"] == "mid")
    finding = report.creative_findings[0]
    assert finding["shot_id"] == "s2"
    assert finding["timestamp_seconds"] == expected_sample["timestamp_seconds"]
    assert finding["category"] == "generic_stock_imagery"
    assert finding["severity"] == "warn"
    assert finding["confidence"] == 0.91
    assert finding["suggested_correction"] == "Use the warm material backdrop established in s1 behind the bottle."
    assert finding["must_remain_unchanged"] == ["product bottle", "logo placement"]
    assert report.creative_quality_calibration == "unverified_until_calibrated_on_real_generated_footage"
    assert len([call for call in report.tool_calls if call.tool == "openrouter/router/vision"]) == 1
    creative_call = next(call for call in report.tool_calls if call.tool == "semantic.creative_quality")
    assert creative_call.arguments["sampled_frames"] == 6
    assert creative_call.result["findings"] == 1


def test_creative_categories_cover_each_requested_quality_dimension():
    from semantic.core_adapter import CREATIVE_CATEGORIES

    assert {
        "product_identity", "brand_consistency", "narrative_coherence", "originality", "commercial_appeal",
        "generic_stock_imagery", "excessive_visual_effects", "repetitive_composition", "unnecessary_spectacle",
    } <= CREATIVE_CATEGORIES


def test_measure_discards_noncreative_or_unbound_findings_without_requesting_regeneration(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    candidate = Candidate(candidate_id="cand", brief_id="b", plan_id="p", asset_uri=demo["edited_video"])
    plan = Plan(plan_id="p", brief_id="b", concept="product", format="film", duration_s=1,
                shots=[Shot(shot_id="s1", duration_s=1, description="Product reveal")])
    brief = Brief(brief_id="b", path="brief", title="brief", text="Show the product")
    analysis = {
        "source_sha256": hashlib.sha256(Path(candidate.asset_uri).read_bytes()).hexdigest(),
        "coverage": 0.8,
        "evidence": "Product visible.",
        "frame_observations": [{"frame_index": 6, "labels": ["product"]}],
        "creative_sampled_frames": [{"shot_id": "s1", "frame_index": 6, "timestamp_seconds": 0.5, "phase": "mid"}],
        "creative_findings": [
            {"shot_id": "s1", "timestamp_seconds": 0.5, "category": "physics", "severity": "fail", "confidence": 0.9,
             "evidence": "Gravity is wrong.", "suggested_correction": "Fix gravity.", "must_remain_unchanged": []},
            {"shot_id": "missing", "timestamp_seconds": 0.5, "category": "commercial_appeal", "severity": "warn", "confidence": 0.8,
             "evidence": "Unfocused.", "suggested_correction": "Focus it.", "must_remain_unchanged": []},
            {"shot_id": "s1", "timestamp_seconds": 0.2, "category": "commercial_appeal", "severity": "warn", "confidence": 0.8,
             "evidence": "The product benefit is not demonstrated.", "suggested_correction": "Show the intended use in the first second.", "must_remain_unchanged": ["product"]},
        ],
    }

    report = measure(candidate=candidate, plan=plan, brief=brief, workdir=tmp_path, multimodal_analysis=analysis)

    assert report.creative_findings == []
    assert not any(call.tool == "semantic.creative_quality" for call in report.tool_calls)


def test_evidence_based_report_is_compatible_with_core_acceptance_policy(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    candidate = Candidate(candidate_id="cand", brief_id="b", plan_id="p", asset_uri=demo["edited_video"])
    plan = Plan(plan_id="p", brief_id="b", concept="product", format="film", duration_s=1, must_keep=[], shots=[])
    brief = Brief(brief_id="b", path="brief", title="brief", text="show product")
    analysis = {"source_sha256": hashlib.sha256(Path(candidate.asset_uri).read_bytes()).hexdigest(), "coverage": 0.9,
                "creative_sampled_frames": [{"frame_index": 0}],
                "engagement": 0.8, "evidence": "product visible", "frame_observations": [{"frame_index": 0, "labels": ["product"]}]}
    report = measure(candidate=candidate, plan=plan, brief=brief, workdir=tmp_path, multimodal_analysis=analysis)
    assert "creative_findings" not in (report.model_extra or {})
    assert "creative_quality_calibration" not in (report.model_extra or {})
    visual = VisualReport(candidate_id=candidate.candidate_id, checks=[VisualCheck(name="composition", score=0.9)])
    decision = pol.decide(pol.Policy(), plan, candidate.candidate_id, visual, report, can_revise=True)
    # legacy Q is compatible (above the unchanged threshold); certification additionally needs the 2.1
    # mandatory evaluation, which this semantic-only test does not provide
    assert decision.score >= pol.Policy().accept_at
    assert {k for k, v in decision.gates.items() if not v} == {"mandatory_checks"}


def test_measure_distinguishes_missing_mask_from_verified_loss(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    source = Path(demo["original_video"])
    changed = tmp_path / "changed.mp4"
    frames, fps = _frames(source)
    frames[0][22:42, 20:48] = 0
    from semantic.apply import _write_video
    _write_video(changed, frames, fps)
    parent = Candidate(candidate_id="parent", brief_id="b", plan_id="p", asset_uri=str(source))
    candidate = Candidate(candidate_id="child", brief_id="b", plan_id="p", asset_uri=str(changed))
    masks = np.load(demo["masks"])
    layer = SemanticLayer("product", "product", __import__("semantic").MaskSequence("product", masks), locked=True)
    plan = Plan(plan_id="p", brief_id="b", concept="product", format="film", duration_s=1, must_keep=["product", "logo"], shots=[])
    brief = Brief(brief_id="b", path="brief", title="brief", text="product")
    report = measure(candidate=candidate, parent=parent, plan=plan, brief=brief, workdir=tmp_path, layers=[layer],
                     multimodal_analysis={"source_sha256": hashlib.sha256(changed.read_bytes()).hexdigest(), "coverage": 1,
                                          "creative_sampled_frames": [{"frame_index": 0}],
                                          "evidence": "product seen", "frame_observations": [{"frame_index": 0, "labels": ["product"]}]})

    assert report.preservation[0].status in {"drifted", "lost"}
    assert report.unavailable_preservation == [{"element": "logo", "reason": "no locked mask matched requested element"}]


def test_apply_returns_new_candidate_without_changing_source(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    candidate = Candidate(candidate_id="cand_source", brief_id="brief-1", plan_id="plan-1", asset_uri=demo["original_video"])
    masks = __import__("numpy").load(demo["masks"])
    layer = SemanticLayer("product", "product", __import__("semantic").MaskSequence("product", masks), locked=True)

    edited = apply(
        candidate=candidate, workdir=tmp_path, layers=[layer], background_asset_uri=demo["edited_video"],
    )

    assert edited.parent_id == candidate.candidate_id
    assert edited.asset_uri != candidate.asset_uri
    assert Path(edited.asset_uri).is_file()


def test_apply_rejects_an_unlocked_or_empty_repair_mask(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    candidate = Candidate(candidate_id="cand", brief_id="brief", plan_id="plan", asset_uri=demo["original_video"])
    masks = np.load(demo["masks"])
    unlocked = SemanticLayer("product", "product", __import__("semantic").MaskSequence("product", masks), locked=False)
    with pytest.raises(ValueError, match="locked"):
        apply(candidate=candidate, workdir=tmp_path, layers=[unlocked], background_asset_uri=demo["edited_video"])
    empty = SemanticLayer("product", "product", __import__("semantic").MaskSequence("product", [np.zeros_like(masks[0]) for _ in masks]), locked=True)
    with pytest.raises(ValueError, match="protected pixels"):
        apply(candidate=candidate, workdir=tmp_path, layers=[empty], background_asset_uri=demo["edited_video"])


def test_apply_preserves_audio_duration_frame_count_and_protected_product(tmp_path: Path):
    demo = run_demo(tmp_path / "demo")
    source = tmp_path / "with-audio.mp4"
    subprocess.run([
        _ffmpeg(), "-y", "-i", str(demo["original_video"]), "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000:duration=1",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-shortest", str(source),
    ], check=True, capture_output=True)
    before = source.read_bytes()
    candidate = Candidate(candidate_id="audio-source", brief_id="brief", plan_id="plan", asset_uri=str(source))
    masks = np.load(demo["masks"])
    layer = SemanticLayer("product", "product", __import__("semantic").MaskSequence("product", masks), locked=True)

    edited = apply(candidate=candidate, workdir=tmp_path, layers=[layer], background_asset_uri=demo["edited_video"])
    input_frames, input_fps = _frames(source)
    output_frames, output_fps = _frames(Path(edited.asset_uri))

    assert source.read_bytes() == before
    assert len(output_frames) == len(input_frames)
    assert output_fps == pytest.approx(input_fps)
    assert _decoded_audio(Path(edited.asset_uri)) == _decoded_audio(source)
    assert edited.params["media_verification"]["audio_preserved"] is True
