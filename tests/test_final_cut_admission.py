"""CR-031: final-cut evaluation is priced from admitted, fingerprint-bound prices and counted against an admitted
per-family allowance. Offline: the local fake transport (`VLMTransport` fixture) makes no network request and
marks itself paid only so the Gateway applies production pricing. Nothing is spent or uploaded for real."""
import pytest

from core import final_cut
from core.analyzers import OCR_ENDPOINT, VLM_ENDPOINT
from core.evaluation import Question
from core.providers import SpendingPolicy, SyncGateway
from core.schemas import Plan, Shot
from tests.test_artistic_and_analyzers import _in_run
from tests.test_vlm_migration_sites import PRODUCTION_UNPRICED, Recording

POLICY = {**PRODUCTION_UNPRICED, "max_requests": 60}
PRICES = {VLM_ENDPOINT: 0.01, OCR_ENDPOINT: 0.002, "upload": 0.0}


def _plan(text=""):
    return Plan(brief_id="b", concept="red flower film", format="ad", duration_s=4,
                shots=[Shot(shot_id="s1", duration_s=2, description="red flower",
                            modality="source_photo", motion_requirement="none", on_screen_text=text),
                       Shot(shot_id="s2", duration_s=2, description="logo",
                            modality="source_photo", motion_requirement="none")])


def _png(tmp_path, name="cut.png"):
    p = tmp_path / name
    p.write_bytes(bytes.fromhex("89504e470d0a1a0a") + b"fixture")
    return p


def test_prepared_production_gateway_refuses_priced_final_cut_without_context(tmp_path):
    import asyncio
    from core.config import ExecutionConfig
    from core.entry import prepare
    from core.modules import Modules

    wire = Recording({})
    config = ExecutionConfig(paid_authorized=True, uploads_authorized=True, max_spend_usd=1, max_requests=60)
    modules = Modules(render=None, measure_visual=None, apply_visual=None, measure_semantic=None, sources={})
    gateway = prepare(config, transport=wire, modules=modules).gateway

    async def exercise():
        upload = await gateway.upload(_png(tmp_path), operation="eval.upload")
        request = await gateway.call(VLM_ENDPOINT, {}, operation="eval.vlm", cost_estimate_usd=.01, timeout_s=2)
        return upload, request

    for use_asset_scope in (False, True):
        from contextlib import nullcontext
        scope = final_cut.admitted_assets(gateway) if use_asset_scope else nullcontext()
        with scope:
            upload, request = asyncio.run(exercise())
        assert upload.status == request.status == "skipped_budget"
    assert not wire.uploads and not wire.calls


def test_items_cover_every_final_cut_family_including_unexpected_text(monkeypatch):
    fams = {(i["family"], i["route"]) for i in final_cut.items(_plan())}
    assert {("vision", VLM_ENDPOINT), ("semantic", VLM_ENDPOINT), ("eval", VLM_ENDPOINT)} <= fams  # artistic on
    monkeypatch.setenv("SLON_ARTISTIC_REVIEW", "0")
    assert ("eval", VLM_ENDPOINT) not in {(i["family"], i["route"]) for i in final_cut.items(_plan())}
    monkeypatch.delenv("SLON_ARTISTIC_REVIEW")
    assert not any(r == OCR_ENDPOINT for _, r in fams)
    with_text = final_cut.items(_plan("SPRING SALE"))
    assert sum(i["count"] for i in with_text if i["route"] == OCR_ENDPOINT) >= 1
    assert all(i["scope"] == "final_cut" for i in with_text)
    plan = _plan()
    generated = plan.shots[0].model_copy(update={"modality": "generated_still"})
    without_overlay = plan.model_copy(update={"shots": [generated, plan.shots[1]]})
    assert sum(i["count"] for i in final_cut.items(without_overlay) if i["route"] == OCR_ENDPOINT) == 1


def test_unpriced_or_over_cap_final_cut_is_not_admitted():
    from core.providers import ProviderGateway
    from tests.test_vlm_migration_sites import Recording as R
    gw = ProviderGateway(R({}), spending=SpendingPolicy(**POLICY))
    with pytest.raises(final_cut.FinalCutNotAdmitted, match="unknown|price"):
        final_cut.admit(_plan(), gw, {})                         # no admitted price: exposure unknown, blocks
    tight = ProviderGateway(R({}), spending=SpendingPolicy(**{**POLICY, "max_requests": 2}))
    with pytest.raises(final_cut.FinalCutNotAdmitted):
        final_cut.admit(_plan(), tight, PRICES)                  # more requests than are left
    assert final_cut.admit(_plan(), gw, PRICES).exposure["usd_bound"] == pytest.approx(0.04)   # vision 2 + semantic 1 + artistic 1 VLM, uploads $0


def test_admitted_stage_prices_default_analyzers_and_refuses_beyond_the_allowance(tmp_path):
    from core.analyzers import default
    image = _png(tmp_path)
    transport = Recording({"answers": [{"id": "c@s1", "state": "PASS", "confidence": 0.9}]})

    def work():
        # Core's clip-check family as admitted for one motion asset without a report: ONE VLM request
        allowance = final_cut.Allowance(prices=dict(PRICES), remaining={("eval", VLM_ENDPOINT): 1,
                                                                        ("eval", "upload"): 4}, exposure={})
        outcomes = []
        with final_cut.stage(allowance):
            for i in range(2):                                   # eval family: ONE VLM request admitted
                try:
                    outcomes.append(default().inspect_image(image, [Question(f"c{i}@s1", "composition",
                                                                             f"subject {i}", "s1")]))
                except Exception as error:                       # noqa: BLE001 - refusal is the outcome
                    outcomes.append(error)
        return outcomes, allowance
    (outcomes, allowance), gw = _in_run(transport, SpendingPolicy(**POLICY), work)
    assert len(transport.calls) == 1                              # the second was refused before any transfer
    assert gw.spent_usd() == pytest.approx(0.01)
    assert isinstance(outcomes[1], Exception) or allowance.refused
    assert any("allowance exhausted" in r for r in allowance.refused)


def test_route_not_admitted_is_refused_at_zero_and_nothing_changes_outside_a_stage(tmp_path):
    from core.providers import ProviderGateway  # noqa: F401
    transport = Recording({"results": "x"})

    def work():
        allowance = final_cut.admit(_plan(), _gateway(), PRICES)
        sg = SyncGateway.current()
        with final_cut.stage(allowance):
            moge = sg.call("fal-ai/moge", {"image_url": "https://cdn/x"}, operation="vision.moge",
                           timeout_s=5, cost_estimate_usd=0.01)
        assert final_cut.current() is None and final_cut.price(VLM_ENDPOINT) is None
        return moge
    moge, gw = _in_run(transport, SpendingPolicy(**POLICY), work)
    assert moge.status == "skipped_budget" and "not admitted" in moge.error
    assert transport.calls == [] and gw.spent_usd() == 0


def test_adapter_quote_cannot_override_the_admitted_price():
    transport = Recording({})

    def work():
        with final_cut.stage(final_cut.admit(_plan(), _gateway(), PRICES)):
            return SyncGateway.current().call(VLM_ENDPOINT, {}, operation="eval.vlm",
                                              timeout_s=5, cost_estimate_usd=.001)

    result, gateway = _in_run(transport, SpendingPolicy(**POLICY), work)
    assert result.ok and len(transport.calls) == 1
    assert gateway.spent_usd() == pytest.approx(.01)


@pytest.mark.parametrize("bounds,subject,end,state", [
    (None, True, 1.5, "NOT_VERIFIED"), ([0, 4], True, 1.5, "NOT_VERIFIED"),
    ([0, 2], False, 1.5, "NOT_VERIFIED"), ([0, 2], None, 1.5, "NOT_VERIFIED"),
    ([0, 2], True, float("nan"), "NOT_VERIFIED"), ([0, 2], True, 0.2, "NOT_VERIFIED"),
    ([0, 2], True, 1.5, "PASS"),
])
def test_subject_motion_requires_explicit_localized_evidence(monkeypatch, bounds, subject, end, state):
    from core.analyzers import GatewayVLM
    analyzer = GatewayVLM(None)
    def answer(paths, statements, context, deadline):
        assert "exclude background movement" in statements[0][1]
        return {"0": {"holds": True, "evidence": "The named subject opens" if subject else "Background moved",
                      "frame_range": bounds, "subject_motion": subject}}

    monkeypatch.setattr(analyzer, "_ask", answer)
    result = analyzer.inspect_frames([(0.25, "a"), (0.5, "b"), (end, "c")],
                                     [Question("action:s1", "action", "The trunk lid opens")])["action:s1"]
    assert result.state == state
    assert result.time_s == ((0.25, 1.5) if state == "PASS" else None)


def test_final_cut_ocr_uses_the_admitted_price_without_operator_env(tmp_path, monkeypatch):
    import textcheck
    monkeypatch.delenv("SLON_OCR_COST_USD", raising=False)
    monkeypatch.setattr(textcheck, "FAL_OCR", OCR_ENDPOINT)
    png = _png(tmp_path, "frame.png")
    transport = Recording({"results": "SPRING SALE"})

    def work():
        allowance = final_cut.admit(_plan("SPRING SALE"), _gateway(), PRICES)
        with final_cut.stage(allowance):
            return textcheck._fal_ocr(png)
    _, gw = _in_run(transport, SpendingPolicy(**POLICY), work)
    assert len(transport.uploads) == 1 and len(transport.calls) == 1
    assert gw.spent_usd() == pytest.approx(0.002)


def _gateway():
    from core import execution
    return execution.current().gateway


def test_optional_moge_is_skipped_before_upload_when_not_admitted(tmp_path):
    """Reproduced first: MoGe uploaded a keyframe (consuming the vision uploads admitted for the slop critic)
    and only then had its unadmitted request refused."""
    import numpy as np
    from vision.fal_geometry import escalate_shot_geometry_moge
    transport = Recording({})
    frames = np.zeros((2, 8, 8, 3), dtype=np.uint8)

    def work():
        allowance = final_cut.admit(_plan(), _gateway(), PRICES)
        with final_cut.stage(allowance):
            out = escalate_shot_geometry_moge(frames, tmp_path)
        return out, allowance.remaining[("vision", "upload")]
    (out, uploads_left), _ = _in_run(transport, SpendingPolicy(**POLICY), work)
    assert out is None and transport.uploads == [] and transport.calls == []
    assert uploads_left == final_cut.VISION_UPLOADS


@pytest.mark.parametrize("prices", [PRICES, {}])
def test_pipeline_round_admits_final_cut_or_degrades(prices, monkeypatch):
    import asyncio
    from core import execution, pipeline
    from core.deadline import Deadline
    from core.providers import ProviderGateway
    from core.schemas import Candidate
    from core.trace import Tracer
    monkeypatch.setattr(final_cut, "admitted_prices", lambda: dict(prices))
    tracer = Tracer("brief.md")
    cand = Candidate(candidate_id="c1", brief_id="b", plan_id="p", round=1, asset_uri="cut.mp4")

    async def go():
        gw = ProviderGateway(Recording({}), spending=SpendingPolicy(**POLICY))
        ctx = execution.RunContext(run_id="r", deadline=Deadline.after(60), gateway=gw,
                                   loop=asyncio.get_running_loop())
        with execution.bind(ctx):
            return await pipeline._final_cut_allowance(tracer, _plan(), cand, 1)
    allowance = asyncio.run(go())
    step = next(s for s in tracer.doc["steps"] if s["name"] == "final_cut_admission")
    if prices:
        assert allowance is not None and allowance.exposure["usd_bound"] == pytest.approx(0.04)
        assert step.get("status") != "skipped_budget"
        assert "final_cut:not_admitted:r1" not in tracer.doc["degraded"]
    else:
        assert allowance is None and "final_cut:not_admitted:r1" in tracer.doc["degraded"]
        assert step["status"] == "skipped_budget"


def _cut(tmp_path):
    import subprocess
    from rendering.tools import find_tool
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg not available")
    p = tmp_path / "cut.mp4"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2",
                    "-pix_fmt", "yuv420p", str(p)], check=True, timeout=60)
    return p


@pytest.mark.parametrize("admitted", [True, False])
def test_default_evaluation_attaches_artistic_review_without_changing_the_verdict(tmp_path, monkeypatch, admitted):
    from core.analyzers import default_evaluate
    from core.schemas import Brief, Candidate
    cut = _cut(tmp_path)
    plan = _plan()
    cand = Candidate(candidate_id="c1", brief_id="b", plan_id=plan.plan_id, round=1, asset_uri=str(cut))
    brief = Brief(brief_id="b", path="brief.md", title="flower", text="red flower film")
    scores = {"scores": [{"dimension": d, "score": 4, "rationale": "fixture", "confidence": 0.5}
                         for d in ("originality", "visual_composition", "emotional_impact")]}
    transport = Recording(scores)

    def work(review):
        monkeypatch.setenv("SLON_ARTISTIC_REVIEW", "1" if review else "0")
        allowance = final_cut.admit(plan, _gateway(), PRICES) if admitted else None
        with final_cut.stage(allowance):
            return default_evaluate(candidate=cand, plan=plan, brief=brief, visual=None, semantic=None,
                                    workdir=tmp_path / f"w{int(review)}")
    baseline, _ = _in_run(Recording(scores), SpendingPolicy(**POLICY), lambda: work(False))
    reviewed, gw = _in_run(transport, SpendingPolicy(**POLICY), lambda: work(True))
    assert reviewed.verdict == baseline.verdict and reviewed.checks == baseline.checks
    model = [o for o in reviewed.artistic if o.source == "model_prediction"]
    if admitted:
        assert len(transport.calls) == 1 and len(transport.uploads) == 6
        assert {o.dimension for o in model} == {"originality", "visual_composition", "emotional_impact"}
        assert gw.spent_usd() == pytest.approx(0.01)
    else:                                   # paid run without an admitted allowance: refused before any upload
        assert model == [] and transport.uploads == [] and transport.calls == [] and gw.spent_usd() == 0
