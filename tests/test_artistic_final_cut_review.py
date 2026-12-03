"""Offline helper tests: no real inference or media transfers."""
import json
from types import SimpleNamespace
import pytest
from core import artistic
from core.deadline import Deadline
from core.evaluation import plan_hash, sha256_file
from core.schemas import CheckResult, EvaluationReport, Plan, Shot
from core.vlm_contract import VLM_ENDPOINT


def fixture(tmp_path, paid=False):
    video = tmp_path / "candidate.mp4"
    video.write_bytes(b"fixture video")
    plan = Plan(plan_id="p", brief_id="b", concept="Flower film", format="ad",
                duration_s=2, shots=[Shot(shot_id="s1", duration_s=2, description="flower")])
    report = EvaluationReport(kind="advertisement", subject_uri=str(video), candidate_id="a",
                              plan_hash=plan_hash(plan), subject_sha256=sha256_file(video),
                              checks=[CheckResult(check_id="technical", family="technical",
                                                  state="FAIL", mandatory=True)])
    policy = SimpleNamespace(uploads_authorized=True, paid_authorized=True, allow_unpriced=False,
                             purpose="production", max_call_usd=1, max_total_usd=2, max_requests=20)
    calls, uploads = [], []
    gateway = SimpleNamespace(paid=paid, spending=policy, spent_usd=lambda: 0, admitted_requests=0)
    class GW:
        ctx = SimpleNamespace(gateway=gateway)
        def call(self, endpoint, args, **kwargs):
            calls.append((endpoint, args, kwargs))
            return SimpleNamespace(ok=True, output={"output": json.dumps({"scores": [
                {"dimension": "originality", "score": 4, "rationale": "specific flower motif"},
                {"dimension": "visual_composition", "score": True, "rationale": "invalid boolean"},
                {"dimension": "typography", "score": 5, "rationale": "duplicate"},
                {"dimension": "typography", "score": 3, "rationale": "duplicate"},
                {"dimension": "brand_specificity", "score": 5},
                {"dimension": "editing_rhythm", "score": 5, "rationale": "unsupported"},
                {"dimension": "audiovisual_cohesion", "score": 5, "rationale": "unsupported"},
                42,
            ]})})
    class VLM:
        gw = GW()
        cost = 0.01
        timeout_s = 10
        def _upload(self, path, **kwargs):
            uploads.append(path)
            return "https://fixture.invalid/" + path.name
    return video, plan, report, VLM(), calls, uploads


def samples(video, directory, **kwargs):
    frames = []
    for i in range(artistic.REVIEW_FRAME_COUNT):
        p = directory / f"f{i}.png"
        p.write_bytes(str(i).encode())
        frames.append(p)
    return frames, [i / 4 for i in range(len(frames))]


def test_review_bounded_and_advisory(tmp_path, monkeypatch):
    _, plan, report, vlm, calls, uploads = fixture(tmp_path)
    monkeypatch.setattr(artistic, "_sample_review_frames", samples)
    result = artistic.review_final_cut(report, plan, vlm, workdir=tmp_path, deadline=Deadline.after(30))
    assert len(calls) == 1 and calls[0][0] == VLM_ENDPOINT
    assert len(uploads) == artistic.REVIEW_FRAME_COUNT == 6
    assert result.checks == report.checks and not result.eligible
    assert {o.dimension: o.score for o in result.artistic if o.score is not None} == {"originality": 4.0}
    assert any("subject_sha256=" + report.subject_sha256 == e
               for o in result.artistic for e in o.evidence)
    assert "sparse chronological stills" in calls[0][1]["prompt"]
    assert sum(i["count"] for i in artistic.final_cut_review_items()) == 7


def test_paid_review_without_stage_refuses(tmp_path, monkeypatch):
    _, plan, report, vlm, calls, uploads = fixture(tmp_path, paid=True)
    monkeypatch.setattr("core.final_cut.current", lambda: None)
    monkeypatch.setattr(artistic, "_sample_review_frames", lambda *a, **k: pytest.fail("sampled"))
    with pytest.raises(RuntimeError, match="not admitted"):
        artistic.review_final_cut(report, plan, vlm, workdir=tmp_path)
    assert not calls and not uploads


def test_paid_review_with_admitted_stage(tmp_path, monkeypatch):
    _, plan, report, vlm, calls, uploads = fixture(tmp_path, paid=True)
    allowance = SimpleNamespace(prices={VLM_ENDPOINT: 0.01},
                                remaining={("eval", "upload"): 6, ("eval", VLM_ENDPOINT): 1})
    monkeypatch.setattr("core.final_cut.current", lambda: allowance)
    monkeypatch.setattr(artistic, "_sample_review_frames", samples)
    result = artistic.review_final_cut(report, plan, vlm, workdir=tmp_path)
    assert len(calls) == 1 and len(uploads) == 6 and not result.eligible


def test_changed_subject_rejected_before_transfer(tmp_path, monkeypatch):
    video, plan, report, vlm, calls, uploads = fixture(tmp_path)
    def mutate(*a, **k):
        frames, times = samples(*a, **k)
        video.write_bytes(b"changed")
        return frames, times
    monkeypatch.setattr(artistic, "_sample_review_frames", mutate)
    with pytest.raises(ValueError, match="changed before transfer"):
        artistic.review_final_cut(report, plan, vlm, workdir=tmp_path)
    assert not calls and not uploads


def test_incomplete_samples_refuse_before_transfer(tmp_path, monkeypatch):
    _, plan, report, vlm, calls, uploads = fixture(tmp_path)
    monkeypatch.setattr(artistic, "_sample_review_frames", lambda *a, **k: ([], []))
    with pytest.raises(ValueError, match="incomplete"):
        artistic.review_final_cut(report, plan, vlm, workdir=tmp_path)
    assert not calls and not uploads
