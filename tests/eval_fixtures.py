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
