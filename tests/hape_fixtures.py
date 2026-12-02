"""Shared offline fixtures for HAPE tests (no provider, no network)."""
from core.lineage import canonical_hash
from core.schemas import Brief, BriefFact, CheckResult, EvaluationReport, OverlaySpec, Plan, ReferenceAsset, Shot
from creative.prompt_engine.intent import extract_atoms
from creative.prompt_engine.schemas import PromptComponent, PromptVersion, TemporalSegment

REF_SHA = "a" * 64
BRIEF_TEXT = ('Show exactly two red bottles left of the glass. The camera does not move. '
              'Petals open then close. End with "Spring Sale $29.99" at shop.example.com.')


def brief(text=BRIEF_TEXT):
    return Brief(brief_id="b1", path="briefs/b1.md", title="Spring", text=text)


def plan(camera="locked-off, static framing", overlays=True, facts=True, ref_approved=True):
    ov = [OverlaySpec(overlay_id="o1", text="Spring Sale $29.99", fact_ids=["fact:price"]),
          OverlaySpec(overlay_id="o2", text="shop.example.com")] if overlays else []
    return Plan(plan_id="plan_1", brief_id="b1", concept="c", format="5s", duration_s=5,
                facts=[BriefFact(fact_id="fact:price", value="$29.99", source_id="brief")] if facts else [],
                references=[ReferenceAsset(reference_id="ref:bottle", uri="refs/bottle.png", sha256=REF_SHA,
                                           kind="product", approved=ref_approved)],
                shots=[Shot(shot_id="s1", duration_s=5, description="two bottles", camera=camera,
                            action="petals open then close", end_state="petals closed", reference_ids=["ref:bottle"],
                            overlays=ov)])


def manifest(b=None, p=None):
    return extract_atoms(b or brief(), p or plan())


def version(m, p, *, stage="motion", camera="locked-off static camera", motion=None, subject=None, extra=()):
    comps = [PromptComponent(name="subject", origin="planner",
                             text=subject or "exactly two red bottles left of the glass, the approved bottle"),
             PromptComponent(name="camera", origin="user", text=camera),
             PromptComponent(name="motion", origin="planner",
                             text=motion or "Petals open then close around the bottles; petals closed at the end"),
             *extra]
    return PromptVersion(run_id="run_1", plan_id=p.plan_id, plan_sha256=canonical_hash(p), shot_id="s1",
                         stage=stage, shot_duration_s=5, intent_sha256=m.content_hash(), components=comps,
                         temporal_segments=[TemporalSegment(segment_id="t1", start_s=0, end_s=2.5, event="petals open"),
                                            TemporalSegment(segment_id="t2", start_s=2.5, end_s=5, event="petals close")],
                         constraints=["The camera does not move."], locked_components=["subject"],
                         references=list(m.references), template_version="hape-test/1")


def report(media_sha, plan_hash, *, candidate="c1", version="unflat-eval/2.1.0", checks=("fact:x",), states=None):
    states = states or {}
    results = [CheckResult(check_id=c, family="action", mandatory=True, state=states[c],
                          reason="" if states[c] in ("PASS", "FAIL") else "fixture: not measured")
               for c in checks if c in states]
    return EvaluationReport(kind="clip", subject_uri="x.mp4", subject_sha256=media_sha, plan_hash=plan_hash,
                            candidate_id=candidate, evaluator_version=version, expected_checks=list(checks),
                            checks=results)
