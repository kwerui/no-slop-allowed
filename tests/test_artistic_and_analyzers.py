"""Artistic review separation, blind review packet, gateway-backed analyzers, and no direct provider path."""
from __future__ import annotations

import asyncio
import csv
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from core import execution
from core.analyzers import GatewayVLM, _judgement, default
from core.artistic import blind_packet, heuristic_observations, ingest_blind_review
from core.deadline import Deadline
from core.evaluation import Question, compare_candidates
from core.modules import call
from core.providers import ProviderGateway, SpendingPolicy, SyncGateway, TransportResult
from core.schemas import (ArtisticObservation, Candidate, CheckResult, EvaluationReport, OverlaySpec, Plan, Shot)
from rendering.tools import find_tool

FFMPEG = find_tool("ffmpeg")


def _plan():
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=2,
                shots=[Shot(shot_id="s1", duration_s=1, description="a",
                            overlays=[OverlaySpec(overlay_id="o", text="Join the No Slop Allowed hackathon now")]),
                       Shot(shot_id="s2", duration_s=1, description="b")])


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg")
def test_heuristic_observations_measure_but_never_score(tmp_path):
    v = tmp_path / "v.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=1:r=24", "-f",
                    "lavfi", "-i", "color=c=blue:s=320x180:d=1:r=24", "-filter_complex", "[0][1]concat=n=2:v=1",
                    "-pix_fmt", "yuv420p", str(v)], check=True, timeout=60)
    obs = {o.dimension: o for o in heuristic_observations(v, _plan())}
    assert obs["editing_rhythm"].score is None and obs["editing_rhythm"].source == "deterministic_heuristic"
    assert "1.0" in " ".join(obs["editing_rhythm"].evidence)              # the red->blue cut at ~1 s
    assert "chars/s" in obs["typography"].evidence[0] and obs["typography"].score is None


def test_blind_packet_hides_labels_and_ingests_human_scores(tmp_path):
    a, b = tmp_path / "before.mp4", tmp_path / "after.mp4"
    a.write_bytes(b"A")
    b.write_bytes(b"B")
    info = blind_packet({"cand_before": a, "cand_after": b}, tmp_path / "review", seed=3)
    packet = Path(info["packet"])
    assert sorted(p.name for p in packet.iterdir()) == ["A.mp4", "B.mp4", "RUBRIC.md", "responses.csv"]
    assert "cand_" not in (packet / "RUBRIC.md").read_text() + (packet / "responses.csv").read_text()
    key = json.loads(Path(info["key"]).read_text())["labels"]
    rows = []
    for reviewer, sa, sb in (("r1", 2, 4), ("r2", 3, 5)):
        rows += [{"reviewer": reviewer, "video": "A", "originality": sa}, {"reviewer": reviewer, "video": "B",
                                                                           "originality": sb}]
    resp = tmp_path / "merged.csv"
    with open(resp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["reviewer", "video", "originality"])
        w.writeheader()
        w.writerows(rows)
    scores = ingest_blind_review(resp, info["key"])
    assert scores[key["A"]][0].score == 2.5 and scores[key["B"]][0].score == 4.5
    assert all(o.source == "human_review" for v in scores.values() for o in v)


def test_model_artistic_predictions_cannot_rescue_failed_candidates():
    ok = CheckResult(check_id="t", family="technical", mandatory=True, state="PASS")
    bad = CheckResult(check_id="fact:x", family="fact", mandatory=True, state="FAIL")
    pred = [ArtisticObservation(dimension=d, score=5, source="model_prediction") for d in ("originality", "typography")]
    # comparable reports (CORE-013): same plan, evidence bound to the exact bytes of each candidate
    a = EvaluationReport(kind="advertisement", subject_uri="a", candidate_id="a", checks=[ok, bad], artistic=pred,
                         subject_sha256="a" * 64, plan_hash="p")
    b = EvaluationReport(kind="advertisement", subject_uri="b", candidate_id="b", checks=[ok],
                         subject_sha256="b" * 64, plan_hash="p")
    r = compare_candidates([a, b])
    assert r.winner_id == "b" and "a" in r.ineligible


def test_vlm_answer_mapping_is_conservative():
    assert _judgement({"holds": True, "evidence": "bag visible"}, "m").state == "PASS"
    assert _judgement({"holds": True, "evidence": ""}, "m").state == "NOT_VERIFIED"     # no evidence, no PASS
    assert _judgement({"holds": None, "evidence": "blurry"}, "m").state == "NOT_VERIFIED"
    f = _judgement({"holds": False, "evidence": "two handles", "bbox": [1, 2, 3, 4]}, "m")
    assert f.state == "FAIL" and f.region == {"bbox": [1, 2, 3, 4]}
    assert _judgement(None, "m").state == "NOT_VERIFIED"


class VLMTransport:
    paid = True
    supports_cancel = True

    def __init__(self):
        self.calls = []

    async def submit(self, endpoint, arguments):
        self.calls.append((endpoint, arguments))
        return f"r{len(self.calls)}"

    async def result(self, endpoint, rid):
        return TransportResult(output={"output": json.dumps({"answers": [
            {"id": "0", "holds": True, "confidence": 0.8, "evidence": "subject centred"},
            {"id": "1", "holds": False, "confidence": 0.7, "evidence": "extra finger", "bbox": [5, 5, 10, 10]}]})})

    async def cancel(self, endpoint, rid):
        return "requested"

    async def upload(self, path):
        return f"https://cdn/{Path(path).name}"


def _in_run(transport, spending, fn, **kw):
    async def go():
        gw = ProviderGateway(transport, spending=spending)
        ctx = execution.RunContext(run_id="r", deadline=Deadline.after(60), gateway=gw,
                                   loop=asyncio.get_running_loop())
        with execution.bind(ctx):
            return await call(fn, **kw), gw
    return asyncio.run(go())


def test_gateway_vlm_inspects_through_authorized_gateway(tmp_path):
    img = tmp_path / "k.png"
    img.write_bytes(b"x")
    qs = [Question("composition:subject_visible@s1", "composition", "subject visible", "s1"),
          Question("artifact:severe@s1", "artifact", "no severe artefact", "s1")]

    def work(**kw):
        an = default()
        return an.inspect_image(img, qs)
    t = VLMTransport()
    res, gw = _in_run(t, SpendingPolicy(paid_authorized=True, uploads_authorized=True, max_total_usd=1,
                                                    allow_unpriced=True, purpose="test"), work)
    assert res["composition:subject_visible@s1"].state == "PASS"
    assert res["artifact:severe@s1"].state == "FAIL" and res["artifact:severe@s1"].region == {"bbox": [5, 5, 10, 10]}
    assert len(t.calls) == 1 and gw.spent_usd() > 0


def test_unauthorized_analyzers_make_checks_not_verified(tmp_path):
    img = tmp_path / "k.png"
    img.write_bytes(b"x")
    from core.evaluation import _ask

    def work(**kw):
        an = default()
        return _ask(an.inspect_image, img, [Question("q", "artifact", "no artefact", "s1")], None,
                    suggestion_for=lambda q: None, label="image inspection")[0]
    t = VLMTransport()
    checks, gw = _in_run(t, SpendingPolicy(), work)             # nothing authorized
    assert checks[0].state == "NOT_VERIFIED" and "failed" in checks[0].reason and t.calls == []


def test_no_analyzers_outside_a_run_and_no_direct_fal(monkeypatch):
    calls = []
    fake = types.ModuleType("fal_client")
    fake.subscribe = fake.upload_file = lambda *a, **k: calls.append(a)
    monkeypatch.setitem(sys.modules, "fal_client", fake)
    monkeypatch.setenv("FAL_KEY", "test-key-not-used")
    an = default()
    assert an.inspect_image is None and an.ocr is None
    import textcheck
    assert textcheck._fal_ok() is False
    from semantic.core_adapter import MeasurementUnavailable, measure
    c = Candidate(brief_id="b", plan_id="p", asset_uri=__file__)
    with pytest.raises(MeasurementUnavailable):
        from core.schemas import Brief
        measure(candidate=c, plan=_plan(), brief=Brief(brief_id="b", path="b", title="t", text="x"), workdir=Path("."))
    from vision.fal_geometry import probe_fal_keyframe_geometry
    assert probe_fal_keyframe_geometry(__file__) is None
    assert calls == []
    assert os.environ["FAL_KEY"] == "test-key-not-used"


def test_repeated_blind_submissions_do_not_inflate_reviewers(tmp_path):
    """CORE-006: one rating per (reviewer, video, dimension); anonymous rows are not independent reviewers."""
    (tmp_path / "k.json").write_text(json.dumps({"labels": {"A": "c1"}}))
    resp = tmp_path / "r.csv"
    with open(resp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["reviewer", "video", "originality"])
        w.writerows([["r1", "A", 4], ["r1", "A", 5], [" R1 ", "A", 5], ["", "A", 5], ["r2", "A", 1]])
    o = ingest_blind_review(resp, tmp_path / "k.json")["c1"][0]
    assert o.score == 3.0 and "(2 reviewers)" in o.rationale and "mean of 2 blind ratings" in o.rationale
    assert "duplicate_ratings_replaced=2" in o.evidence and "unattributed_rows_ignored=1" in o.evidence


# ── CORE-005: stills cannot verify audiovisual cohesion; the soundtrack is measured, not scored ─────
@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg")
def test_audio_cohesion_is_measured_never_scored_from_stills(tmp_path):
    from core.artistic import model_observations
    silent, music = tmp_path / "silent.mp4", tmp_path / "music.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=1:r=24",
                    "-pix_fmt", "yuv420p", str(silent)], check=True, timeout=60)
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=1:r=24", "-f",
                    "lavfi", "-i", "sine=frequency=440:duration=1", "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(music)], check=True, timeout=60)
    p = _plan().model_copy(update={"shots": [s.model_copy(update={"audio_intent": "music"}) for s in _plan().shots]})
    a = {o.dimension: o for o in heuristic_observations(silent, p)}["audiovisual_cohesion"]
    b = {o.dimension: o for o in heuristic_observations(music, p)}["audiovisual_cohesion"]
    assert a.score is None and b.score is None                     # a listener is needed for a score
    assert "declared audio intent: required" in a.evidence and "no audio stream" in a.evidence
    assert any(e.startswith("audio stream: mean") for e in b.evidence)

    class VLM:                                                     # a stills model that "rates" everything
        timeout_s, cost = 5, 0.0
        asked = ""

        def _upload(self, path):
            return "https://cdn/f.png"

        class gw:
            @staticmethod
            def call(endpoint, args, **kw):
                VLM.asked = args["prompt"]
                out = {"scores": [{"dimension": "audiovisual_cohesion", "score": 5},
                                  {"dimension": "visual_composition", "score": 4}]}
                return types.SimpleNamespace(ok=True, output={"output": json.dumps(out)})
    got = {o.dimension: o for o in model_observations([tmp_path / "f.png"], p, VLM())}
    assert "audiovisual_cohesion" not in VLM.asked and "audiovisual_cohesion" not in got
    assert got["visual_composition"].score == 4 and got["visual_composition"].source == "model_prediction"


# ── CORE-004: advisory ordering only on a common, traceable rubric basis ──────────────────────────
def test_artistic_order_needs_same_source_and_dimensions():
    ok = CheckResult(check_id="t", family="technical", mandatory=True, state="PASS")

    def rep(cid, *obs):
        return EvaluationReport(kind="advertisement", subject_uri=cid, candidate_id=cid, checks=[ok],
                                subject_sha256=cid[0] * 64, plan_hash="p", artistic=list(obs))
    human = lambda d, s: ArtisticObservation(dimension=d, score=s, source="human_review")
    model = lambda d, s: ArtisticObservation(dimension=d, score=s, source="model_prediction")
    # a high model opinion on one candidate vs a human rating on the other is not a comparable basis
    r = compare_candidates([rep("a", human("originality", 2)), rep("b", model("originality", 5))])
    assert r.ranking == ["a", "b"] and r.artistic_basis == {} and "input order" in r.basis
    # only the dimensions EVERY eligible candidate was rated on count; human review is preferred
    r = compare_candidates([rep("a", human("originality", 3), human("typography", 1), model("originality", 1)),
                            rep("b", human("originality", 4), model("originality", 5))])
    assert r.winner_id == "b" and r.artistic_basis["source"] == "human_review"
    assert r.artistic_basis["dimensions"] == ["originality"]
    assert r.artistic_basis["observations"]["a"] == {"originality": [3.0]}
    # technical eligibility stays first: a better rubric score cannot rescue an ineligible candidate
    bad = CheckResult(check_id="fact:x", family="fact", mandatory=True, state="FAIL")
    c = EvaluationReport(kind="advertisement", subject_uri="c", candidate_id="c", checks=[ok, bad],
                         subject_sha256="c" * 64, plan_hash="p", artistic=[human("originality", 5)])
    r = compare_candidates([c, rep("a", human("originality", 1))])
    assert r.winner_id == "a" and "c" in r.ineligible


def test_unpriced_production_vlm_refuses_before_external_transfer(tmp_path):
    img = tmp_path / "ref.png"
    img.write_bytes(b"offline fixture")
    class TrackingTransport(VLMTransport):
        def __init__(self):
            super().__init__()
            self.uploads = []
        async def upload(self, path):
            self.uploads.append(path)
            return await super().upload(path)
    transport = TrackingTransport()
    def work(**kw):
        an = default()
        from core.evaluation import _ask
        return _ask(an.inspect_image, img, [Question("q", "artifact", "no artefact", "s1")],
                    None, suggestion_for=lambda q: None, label="image inspection")[0]
    checks, gw = _in_run(transport, SpendingPolicy(paid_authorized=True, uploads_authorized=True,
                          max_total_usd=10, max_requests=20), work)
    assert checks[0].state == "NOT_VERIFIED"
    assert transport.uploads == [] and transport.calls == []
    assert gw.admitted_requests == 0


def test_migrated_vlm_sends_documented_fields_through_gateway(tmp_path):
    img = tmp_path / "ref.png"
    img.write_bytes(b"offline fixture")
    transport = VLMTransport()
    def work(**kw):
        an = default()
        return an.inspect_image(img, [Question("q", "artifact", "no artefact", "s1")])
    checks, gw = _in_run(transport, SpendingPolicy(paid_authorized=True, uploads_authorized=True,
                          max_total_usd=2, max_requests=10, allow_unpriced=True, purpose="test"), work)
    endpoint, arguments = transport.calls[0]
    assert endpoint == "openrouter/router/vision"
    assert set(arguments) == {"model", "prompt", "system_prompt", "image_urls", "max_tokens", "enable_web_search"}
    assert arguments["max_tokens"] == 4096 and arguments["enable_web_search"] is False
    assert checks["q"].state == "PASS"
