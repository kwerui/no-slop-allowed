from pathlib import Path

import numpy as np
import pytest

from core.schemas import Brief, Candidate, NextAction, Plan, SemanticReport, Shot
from semantic.models import MaskSequence, SemanticLayer
from semantic.repair import load_layers, repair, serialize_layers
from semantic.demo import run_demo


def _inputs(tmp_path: Path, *, empty_mask: bool = False):
    demo = run_demo(tmp_path / "demo")
    masks = np.load(demo["masks"])
    if empty_mask:
        masks = np.zeros_like(masks, dtype=bool)
    layer = SemanticLayer("product", "product", MaskSequence("product", masks), locked=True)
    layers_uri = serialize_layers([layer], tmp_path / "repair-inputs", source=Path(demo["original_video"]))
    candidate = Candidate(
        candidate_id="source", brief_id="brief", plan_id="plan", asset_uri=demo["original_video"],
        params={"semantic_repair": {"layers_uri": layers_uri, "background_asset_uri": demo["edited_video"]}},
    )
    plan = Plan(plan_id="plan", brief_id="brief", concept="product reveal", format="film", duration_s=1,
                must_keep=["product"], shots=[Shot(shot_id="s1", duration_s=1, description="product reveal")])
    report = SemanticReport(candidate_id="source", reference_id="brief", brief_coverage=0.9)
    # SEM-004: the edit target is the background; the product is protected via plan.must_keep
    action = NextAction(route_to="semantic", targets=["background"], instructions="Replace the background only")
    brief = Brief(brief_id="brief", path="brief.md", title="brief", text="product reveal")
    return candidate, plan, report, action, brief


def test_repair_loads_serialized_assets_and_records_frontend_paths(tmp_path: Path):
    candidate, plan, report, action, brief = _inputs(tmp_path)

    repaired = repair(candidate=candidate, report=report, action=action, plan=plan, brief=brief, workdir=tmp_path)

    artifacts = repaired.params["semantic_repair_artifacts"]
    assert repaired.parent_id == candidate.candidate_id
    assert Path(repaired.asset_uri).is_file()
    assert Path(artifacts["layers_uri"]).is_file()
    assert Path(artifacts["tracking_manifest_uri"]).is_file()
    assert artifacts["mask_uris"]
    assert all(Path(uri).is_file() for uri in artifacts["mask_uris"])
    assert repaired.params["media_verification"]["source_unchanged"] is True
    assert any(call.tool == "semantic.repair" for call in repaired.tool_calls)


def test_repair_rejects_empty_serialized_masks_without_creating_a_child(tmp_path: Path):
    candidate, plan, report, action, brief = _inputs(tmp_path, empty_mask=True)

    with pytest.raises(ValueError, match="protected pixels"):
        repair(candidate=candidate, report=report, action=action, plan=plan, brief=brief, workdir=tmp_path)

    assert not list((tmp_path / "semantic").glob("source-r*.mp4"))


def test_load_layers_rejects_a_non_object_manifest(tmp_path: Path):
    manifest = tmp_path / "invalid-layers.json"
    manifest.write_text("[]")

    with pytest.raises(ValueError, match="manifest is invalid"):
        load_layers(manifest)


def test_repair_rejects_a_protected_object_without_a_matching_locked_layer(tmp_path: Path):
    candidate, plan, report, action, brief = _inputs(tmp_path)
    plan = plan.model_copy(update={"must_keep": ["product", "logo"]})

    with pytest.raises(ValueError, match="no locked layer"):
        repair(candidate=candidate, report=report, action=action, plan=plan, brief=brief, workdir=tmp_path)


def test_repair_uses_an_explicitly_authorised_injected_sam_segmenter(tmp_path: Path):
    candidate, plan, report, action, brief = _inputs(tmp_path)
    candidate = candidate.model_copy(update={
        "params": {"semantic_repair": {"background_asset_uri": candidate.params["semantic_repair"]["background_asset_uri"]}},
    })
    masks = np.load(run_demo(tmp_path / "other-demo")["masks"])
    layer = SemanticLayer("product", "product", MaskSequence("product", masks), locked=True)

    class Segmenter:
        def segment_many(self, source, targets, *, height, width):
            assert Path(source) == Path(candidate.asset_uri)
            assert targets == [("product", "product")]
            assert height > 0 and width > 0
            return [layer]

    repaired = repair(
        candidate=candidate, report=report, action=action, plan=plan, brief=brief, workdir=tmp_path,
        segmenter=Segmenter(), allow_remote_segmentation=True,
    )

    assert Path(repaired.params["semantic_repair_artifacts"]["layers_uri"]).is_file()
