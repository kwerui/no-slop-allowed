"""Test-only: complete-cut reports bound the way Core requires since BUG-20 (exact bytes, plan, evaluator identity
and the full mandatory inventory). Scripted states; never a measurement or a quality claim."""
from core.evaluation import EVALUATOR_VERSION, advertisement_inventory, plan_hash, sha256_file
from core.schemas import CheckResult, EvaluationReport


def bound_report(candidate, plan, *, state="PASS", evaluator_version=EVALUATOR_VERSION, **extra):
    inventory = advertisement_inventory(plan)
    checks = [CheckResult(check_id=c.split("|")[0], family="technical", mandatory=True, state=state,
                          reason="" if state in ("PASS", "FAIL") else "FIXTURE: unmeasured") for c in inventory]
    return EvaluationReport(kind="advertisement", subject_uri=candidate.asset_uri, candidate_id=candidate.candidate_id,
                            subject_sha256=sha256_file(candidate.asset_uri), plan_id=plan.plan_id,
                            plan_hash=plan_hash(plan), evaluator_version=evaluator_version,
                            expected_checks=inventory, checks=checks, **extra)


def approved_anchor(directory, plan, shot, *, image=None):
    """Test-only production anchor for a generated motion clip (D1/B28): real image bytes on disk, an approved
    keyframe MediaAsset carrying its complete, plan-bound keyframe report, the motion asset's binding fields
    (keyframe_asset_id/keyframe_uri/source_hashes/conditioning) and the clip's base inventory, including the
    `provenance:keyframe` check observing the anchor SHA. Scripted PASS states; never a measurement."""
    from pathlib import Path

    from core.evaluation import asset_required_checks
    from core.schemas import MediaAsset

    path = Path(image) if image is not None else Path(directory) / f"anchor-{shot.shot_id}.png"
    if image is None:
        from PIL import Image
        Image.new("RGB", (32, 18), (90, 60, 40)).save(path)
    sha = sha256_file(path)
    common = dict(plan_id=plan.plan_id, plan_hash=plan_hash(plan), shot_ids=[shot.shot_id],
                  evaluator_version=EVALUATOR_VERSION)
    keyframe_report = EvaluationReport(kind="keyframe", subject_uri=str(path), subject_sha256=sha, **common,
        checks=[CheckResult(check_id=cid, family="composition", mandatory=True, state="PASS",
                            shot_ids=[shot.shot_id]) for cid in asset_required_checks(plan, shot, "keyframe")])
    anchor = MediaAsset(stage="keyframe", shot_id=shot.shot_id, uri=str(path), sha256=sha,
                        actual_media_type="image", validation="PASS",
                        evaluation=keyframe_report.model_dump(mode="json"))
    binding = dict(source_hashes=[sha], keyframe_asset_id=anchor.asset_id, keyframe_uri=anchor.uri,
                   conditioning={"mode": "validated_keyframe", "input_hashes": [sha],
                                 "input_ids": ["asset:" + anchor.asset_id]})
    sid = shot.shot_id
    base = [CheckResult(check_id=cid, family=family, mandatory=True, state="PASS", shot_ids=[sid],
                        observed={"keyframe_sha256": sha} if family == "provenance" else {})
            for cid, family in (("technical:decode", "technical"), ("delivery:aspect", "delivery"),
                                ("delivery:duration", "delivery"), (f"provenance:keyframe@{sid}", "provenance"),
                                (f"temporal:single_take@{sid}", "temporal"))]
    return anchor, binding, base
