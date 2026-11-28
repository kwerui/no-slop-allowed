from pathlib import Path

from core.modules import load
from core.schemas import Brief, Candidate, Plan, Shot
from semantic.demo import run_demo
from semantic.models import SemanticLayer
from semantic.apply import apply


def test_core_discovers_real_semantic_measurement(tmp_path: Path):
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

    modules = load()
    report = modules.measure_semantic(candidate=candidate, plan=plan, brief=brief, workdir=tmp_path)

    assert modules.sources["semantic.measure"] == "semantic.measure"
    assert report.candidate_id == candidate.candidate_id
    assert report.producer == "semantic"
    assert report.tool_calls
    assert report.preservation[0].status == "drifted"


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
