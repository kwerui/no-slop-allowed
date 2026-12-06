"""Local shot amendment after recovery exhaustion (operator step before `--resume`).

When a generated shot exhausted its recovery ladder (`asset-recovery-<shot>-motion.json` outcome `exhausted`),
the existing restaging mechanism can only run if the plan carries an `execution_alternatives` entry, and a camera
move the model never performs cannot be recovered at all. This step amends only that shot in the resume
checkpoint, using existing fields:

- `execution_alternative`: one `same_intent_staging` entry (validated by `shot_direction.execution_alternative`
  against the shot's clear delivery window); production uses it after the ladder, exactly as if planned.
- `camera`: only to a static camera, and only when every exhausted step failed `camera:<shot>`.

An explicit narrative approval can replace the required action and ending alongside the associated opening
and composition. Narrative purpose, duration, references, overlays and modality stay protected. Allow one
amendment of each kind per shot (no loops); the
original checkpoint is archived and every amendment records its originals, justification and evidence hashes.
The plan ID is kept, so unaffected shots replay their saved provider answers; evidence bound to the plan hash is
re-measured on resume against the amended plan.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

STATIC = ("static", "hold", "locked-off")
KEPT = ("narrative_purpose", "subject_actions", "end_state", "duration_s", "keyframe", "reference_ids",
        "overlays", "modality", "requires_exact_identity")


class AmendmentRefused(ValueError):
    pass


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _receipt(work: Path, sid: str) -> tuple[dict, Path]:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",sid):
        raise AmendmentRefused("Invalid shot identifier")
    hits = sorted(work.glob(f"run_*/creative-*/asset-recovery-{sid}-motion.json"))
    if len(hits) != 1:
        raise AmendmentRefused(f"{sid}: expected one motion recovery receipt, found {len(hits)}")
    receipt = json.loads(hits[0].read_text(encoding="utf-8"))
    if receipt.get("outcome") != "exhausted":
        raise AmendmentRefused(f"{sid}: recovery is not exhausted; amend only after the ladder is spent")
    return receipt, hits[0]


def amend_plan(plan: dict, amendment: dict, receipt: dict, *, fps: str, evidence: dict,
               rejected: dict | None = None) -> dict:
    from core.schemas import Plan
    from creative.planning import ensure_generation_ready
    from creative.shot_direction import delivery_windows, execution_alternative
    from rendering.rational import parse_fps

    sid, why = amendment["shot_id"], (amendment.get("justification") or "").strip()
    if (receipt.get("outcome") != "exhausted" or receipt.get("shot_id") != sid
            or receipt.get("stage") != "motion"):
        raise AmendmentRefused(f"{sid}: need the exhausted motion receipt for this shot")
    if not why:
        raise AmendmentRefused(f"{sid}: a justification is required")
    if "editorial_split" in amendment:
        return _editorial_split(plan, amendment, receipt, fps=fps, evidence=evidence, why=why)
    if "still_photography" in amendment:
        return _still_photography(plan, amendment, receipt, fps=fps, evidence=evidence, why=why)
    revised = amendment.get("narrative_revision")
    direct = amendment.get("direct_staging", False)
    if type(direct) is not bool or direct and (
            revised is not None or "camera" in amendment or "execution_alternative" not in amendment):
        raise AmendmentRefused(f"{sid}: direct staging needs only a same-intent execution alternative")
    revision = amendment.get("revision_of")
    if revision is not None and (direct or revised is not None or "camera" in amendment
                                 or "execution_alternative" not in amendment or rejected is None):
        raise AmendmentRefused(f"{sid}: a timing revision needs only a revised alternative and its rejected clip")
    kind = ("timing_revision" if revision is not None else "direct_staging" if direct
            else "narrative" if revised is not None else "staging")
    if set(amendment) - {"shot_id", "justification", "camera", "execution_alternative", "narrative_revision",
                         "direct_staging", "revision_of"}:
        raise AmendmentRefused(f"{sid}: unsupported amendment fields")
    cp = plan["creative_planning"]
    if any(r["shot_id"] == sid and r.get("kind","staging") == kind for r in cp.get("shot_amendments", [])):
        raise AmendmentRefused(f"{sid}: already amended for {kind}")
    spec = next(s for s in cp["selected_concept"]["shots"] if s["shot_id"] == sid)
    shot = next(s for s in plan["shots"] if s["shot_id"] == sid)
    before = {"camera": shot.get("camera"), "camera_movement": spec.get("camera_movement"),
              "execution_alternatives": spec.get("execution_alternatives")}
    kept = {k: json.dumps(spec.get(k), sort_keys=True) for k in KEPT}
    if revised is not None:
        fields = {"subject_actions","end_state","keyframe","composition"}
        if (not isinstance(revised,dict) or set(revised) != fields | {"approval"}
                or "camera" in amendment or "execution_alternative" in amendment
                or not isinstance(revised["approval"],str) or not revised["approval"].strip()
                or not all(isinstance(revised[k],str) and revised[k].strip() for k in fields - {"subject_actions"})
                or not isinstance(revised["subject_actions"],list) or len(revised["subject_actions"]) != 1
                or not isinstance(revised["subject_actions"][0],str) or not revised["subject_actions"][0].strip()):
            raise AmendmentRefused(f"{sid}: need scope-specific approval, qualified action, ending, opening and composition")
        if spec.get("action_stages"):
            raise AmendmentRefused(f"{sid}: required temporal stages need an independently approved amendment")
        before.update({k:spec.get(k) for k in fields})
        spec.update({k:revised[k] for k in fields})
        spec.pop("execution_alternatives",None)
        for k in fields:
            kept.pop(k,None)
    if "camera" in amendment:
        cam = amendment["camera"]
        failed = [any(c == f"camera:{sid}" and s == "FAIL" for c, s in step.get("blocking") or [])
                  for step in receipt["steps"]]
        if cam not in STATIC or not failed or not all(failed):
            raise AmendmentRefused(f"{sid}: camera may only become static after every exhausted step failed camera")
        shot["camera"], spec["camera_movement"] = cam, cam
    if revision is not None:
        # One bounded timing revision: the restaged clip met the action and ending and failed only because its
        # usable (moving) interval was shorter than the shot; only the alternative's timing/staging text changes.
        old, new = spec.get("execution_alternatives") or [], amendment["execution_alternative"]
        asset, ev = rejected.get("asset") or {}, rejected.get("evaluation") or {}
        states = {c["check_id"]: c["state"] for c in ev.get("checks") or []}
        changed = {k for k in set(old[0] if old else {}) | set(new) if (old[0] if old else {}).get(k) != new.get(k)}
        if (len(old) != 1 or asset.get("shot_id") != sid or ev.get("subject_sha256") != asset.get("sha256")
                or states.get(f"action:{sid}") != "PASS" or states.get(f"end_state:{sid}") != "PASS"
                or {k for k, v in states.items() if v != "PASS"} != {f"action:usable_interval@{sid}"}
                or changed - {"id", "action_execution", "completion_window"}):
            raise AmendmentRefused(f"{sid}: a timing revision needs a restaged clip that failed only its usable "
                                   "interval, and may change only the alternative's timing and staging text")
        spec["execution_alternatives"] = [new]
    elif "execution_alternative" in amendment:
        if spec.get("execution_alternatives"):
            raise AmendmentRefused(f"{sid}: the plan already authorizes an execution alternative")
        spec["execution_alternatives"] = [amendment["execution_alternative"]]
    if any(json.dumps(spec.get(k), sort_keys=True) != v for k, v in kept.items()):
        raise AmendmentRefused(f"{sid}: amendment would change protected shot intent")
    from creative.planning import to_plan
    expected = to_plan(type("BriefID", (), {"brief_id": plan["brief_id"]})(), cp["selected_concept"],
                       cp["direction"], cp["selection"], plan.get("seed"), capabilities=cp.get("capabilities"),
                       purpose=cp["purpose"]).model_dump(mode="json")
    new_shots, new_meta = expected["shots"], expected["creative_planning"]["shots"]
    for old, new in ((plan["shots"], new_shots), (cp["shots"], new_meta)):
        if [x for x in old if x["shot_id"] != sid] != [x for x in new if x["shot_id"] != sid]:
            raise AmendmentRefused(f"{sid}: recompiling the amended concept would change other shots")
    plan["shots"], cp["shots"] = new_shots, new_meta      # only the amended shot differs
    shot = next(s for s in plan["shots"] if s["shot_id"] == sid)
    model = Plan.model_validate(plan)                      # revalidate the whole amended plan
    ensure_generation_ready(model, executor="modality-aware-v2")
    ticks, clear, _ = delivery_windows(model, parse_fps(fps))[sid]
    rate = parse_fps(fps)
    alternative = execution_alternative(spec, start_s=float(clear / rate), finish_by_s=float((ticks - 1) / rate))
    if direct:
        failures = {cid.partition(":")[0] for step in receipt["steps"]
                    for cid,state in step.get("blocking",()) if state == "FAIL"}
        rejected_sha = receipt["steps"][-1].get("sha256") if receipt["steps"] else None
        if (alternative is None or not alternative.refresh_anchor
                or not failures.intersection(alternative.applicable_defects)
                or not re.fullmatch("[0-9a-f]{64}",rejected_sha or "")):
            raise AmendmentRefused(f"{sid}: direct staging requires a refreshed anchor and measured matching failure")
    cp.setdefault("shot_amendments", []).append({
        "shot_id": sid, "kind":kind, "justification": why, "before": before,
        "after": {"camera": shot.get("camera"), "camera_movement": spec.get("camera_movement"),
                  "execution_alternatives": spec.get("execution_alternatives"),
                  **({k:spec[k] for k in fields} if revised is not None else {})},
        **({"approval":revised["approval"]} if revised is not None else {}),
        **({"rejected_sha256":rejected_sha} if direct else {}),
        **({"revised_from": {"asset_sha256": rejected["asset"]["sha256"],
                             "report_id": rejected["evaluation"].get("report_id")}} if revision is not None else {}),
        "evidence": evidence, "exhausted_defects": sorted({c for st in receipt["steps"]
                                                           for c, s in st.get("blocking") or [] if s == "FAIL"}),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return plan


SPLIT_FIELDS = {"shot_id", "subject_actions", "keyframe", "composition", "end_state", "duration_s",
                "continuity_from_previous"}


def _editorial_split(plan, amendment, receipt, *, fps, evidence, why):
    """Replace one exhausted shot with two consecutive shots joined by an intentional editorial cut.

    The pair keeps the original's narrative purpose, subject, brand link, facts, lighting, setting, materials,
    references, modality and audio, and its exact total duration, so every other shot and the film's length are
    untouched. Each half needs a single qualified action (checked by planning validation); the first half keeps
    the shot ID and the original incoming continuity. Allowed once per shot with an explicit approval."""
    from core.schemas import Plan
    from creative.planning import ensure_generation_ready, to_plan
    from creative.shot_direction import delivery_windows
    from rendering.rational import parse_fps

    sid, split = amendment["shot_id"], amendment["editorial_split"]
    cp = plan["creative_planning"]
    if set(amendment) - {"shot_id", "justification", "editorial_split"}:
        raise AmendmentRefused(f"{sid}: an editorial split is a separate amendment")
    if any(r["shot_id"] == sid and r.get("kind") == "editorial_split" for r in cp.get("shot_amendments", [])):
        raise AmendmentRefused(f"{sid}: already amended for editorial_split")
    if (not isinstance(split, dict) or set(split) != {"approval", "shots"} or not isinstance(split["approval"], str)
            or not split["approval"].strip() or not isinstance(split["shots"], list) or len(split["shots"]) != 2):
        raise AmendmentRefused(f"{sid}: an editorial split needs an approval and exactly two shots")
    shots = cp["selected_concept"]["shots"]
    index = next(i for i, s in enumerate(shots) if s["shot_id"] == sid)
    original, first, second = shots[index], *split["shots"]
    taken = {s["shot_id"] for s in shots}
    if (any(set(h) - SPLIT_FIELDS or not SPLIT_FIELDS - {"continuity_from_previous"} <= set(h) for h in (first, second))
            or first["shot_id"] != sid or "continuity_from_previous" in first
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(second["shot_id"])) or second["shot_id"] in taken
            or not isinstance(second.get("continuity_from_previous"), dict)
            or any(not isinstance(h["subject_actions"], list) or len(h["subject_actions"]) != 1 for h in (first, second))
            or any(type(h["duration_s"]) not in (int, float) or h["duration_s"] <= 0 for h in (first, second))
            or abs(first["duration_s"] + second["duration_s"] - original["duration_s"]) > 1e-9):
        raise AmendmentRefused(f"{sid}: split halves must keep the shot ID, add one new ID, and sum to the duration")
    base = {k: v for k, v in original.items() if k not in ("execution_alternatives", "action_stages")}
    halves = [{**base, **first}, {**base, **second}]
    shots[index:index + 1] = halves
    expected = to_plan(type("BriefID", (), {"brief_id": plan["brief_id"]})(), cp["selected_concept"],
                       cp["direction"], cp["selection"], plan.get("seed"), capabilities=cp.get("capabilities"),
                       purpose=cp["purpose"]).model_dump(mode="json")
    ids = {sid, second["shot_id"]}
    for old, new in ((plan["shots"], expected["shots"]),
                     (cp["shots"], expected["creative_planning"]["shots"])):
        if [x for x in old if x["shot_id"] not in ids] != [x for x in new if x["shot_id"] not in ids]:
            raise AmendmentRefused(f"{sid}: recompiling the split would change other shots")
    before = {"shot": next(s for s in plan["shots"] if s["shot_id"] == sid), "spec": original}
    plan["shots"], cp["shots"] = expected["shots"], expected["creative_planning"]["shots"]
    if abs(sum(s["duration_s"] for s in plan["shots"]) - plan["duration_s"]) > 1e-9:
        raise AmendmentRefused(f"{sid}: the split would change the film duration")
    model = Plan.model_validate(plan)
    ensure_generation_ready(model, executor="modality-aware-v2")
    delivery_windows(model, parse_fps(fps))
    cp.setdefault("shot_amendments", []).append({
        "shot_id": sid, "kind": "editorial_split", "justification": why, "approval": split["approval"],
        "before": before, "after": {"shots": halves}, "evidence": evidence,
        "exhausted_defects": sorted({c for st in receipt["steps"] for c, s in st.get("blocking") or [] if s == "FAIL"}),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return plan


def _still_photography(plan, amendment, receipt, *, fps, evidence, why):
    """Realize an exhausted generated-motion shot as a held photograph of its own approved keyframe subject.

    Uses the existing still-photography modality (keyframe stage only, camera hold, no subject action), so no
    motion generation is attempted. Keeps the shot ID, duration, purpose, subject, keyframe, composition, lighting,
    setting, materials and references; only the ending may be restated as the held state. Once per shot."""
    from core.schemas import Plan
    from creative.planning import ensure_generation_ready, to_plan
    from creative.shot_direction import delivery_windows
    from rendering.rational import parse_fps

    sid, still = amendment["shot_id"], amendment["still_photography"]
    cp = plan["creative_planning"]
    if set(amendment) - {"shot_id", "justification", "still_photography"}:
        raise AmendmentRefused(f"{sid}: a still conversion is a separate amendment")
    if any(r["shot_id"] == sid and r.get("kind") == "still_photography" for r in cp.get("shot_amendments", [])):
        raise AmendmentRefused(f"{sid}: already amended for still_photography")
    if (not isinstance(still, dict) or set(still) != {"approval", "end_state"}
            or not all(isinstance(still[k], str) and still[k].strip() for k in still)):
        raise AmendmentRefused(f"{sid}: a still conversion needs an approval and the held end state")
    spec = next(s for s in cp["selected_concept"]["shots"] if s["shot_id"] == sid)
    if spec.get("modality") != "generative_motion":
        raise AmendmentRefused(f"{sid}: only a generated-motion shot can become a held photograph")
    before = {k: spec.get(k) for k in ("modality", "subject_actions", "camera_movement", "end_state",
                                       "capability_id", "execution_alternatives")}
    for k in ("execution_alternatives", "action_stages", "capability_id"):
        spec.pop(k, None)
    spec.update(modality="still_photography", subject_actions=[], camera_movement="hold", end_state=still["end_state"])
    expected = to_plan(type("BriefID", (), {"brief_id": plan["brief_id"]})(), cp["selected_concept"],
                       cp["direction"], cp["selection"], plan.get("seed"), capabilities=cp.get("capabilities"),
                       purpose=cp["purpose"]).model_dump(mode="json")
    for old, new in ((plan["shots"], expected["shots"]), (cp["shots"], expected["creative_planning"]["shots"])):
        if [x for x in old if x["shot_id"] != sid] != [x for x in new if x["shot_id"] != sid]:
            raise AmendmentRefused(f"{sid}: recompiling the still would change other shots")
    plan["shots"], cp["shots"] = expected["shots"], expected["creative_planning"]["shots"]
    model = Plan.model_validate(plan)
    ensure_generation_ready(model, executor="modality-aware-v2")
    delivery_windows(model, parse_fps(fps))
    cp.setdefault("shot_amendments", []).append({
        "shot_id": sid, "kind": "still_photography", "justification": why, "approval": still["approval"],
        "before": before, "after": {k: spec.get(k) for k in ("modality", "subject_actions", "camera_movement", "end_state")},
        "evidence": evidence,
        "exhausted_defects": sorted({c for st in receipt["steps"] for c, s in st.get("blocking") or [] if s == "FAIL"}),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return plan


def amend_checkpoint(brief_dir: Path, amendments: list[dict], *, fps: str = "30/1") -> Path:
    from core.entry import exclusive_pilot
    journal = brief_dir.parent/".provider-journal.jsonl"
    with exclusive_pilot(journal) if journal.is_file() else nullcontext():
        return _amend_checkpoint(brief_dir,amendments,fps=fps)


def _amend_checkpoint(brief_dir, amendments, *, fps):
    path = brief_dir / "plan-checkpoint.json"
    original = path.read_bytes()
    doc = json.loads(original)
    for a in amendments:
        receipt, rpath = _receipt(brief_dir / "work", a["shot_id"])
        evidence = {"recovery_receipt": rpath.name, "recovery_receipt_sha256": _sha(rpath),
                    "checkpoint_sha256": hashlib.sha256(original).hexdigest()}
        rejected = None
        if a.get("revision_of") is not None:
            name = str(a["revision_of"])
            if not re.fullmatch(r"rejected-asset_[0-9a-f]{12}\.json", name) or not (rpath.parent/name).is_file():
                raise AmendmentRefused(f"{a['shot_id']}: revision_of must name a rejected asset record of this run")
            rejected = json.loads((rpath.parent/name).read_text(encoding="utf-8"))
            evidence.update(rejected_record=name, rejected_record_sha256=_sha(rpath.parent/name))
        amend_plan(doc["plan"], a, receipt, fps=fps, evidence=evidence, rejected=rejected)
    n = len(list(brief_dir.glob("plan-checkpoint.before-amendment-*.json"))) + 1
    if path.read_bytes() != original:
        raise AmendmentRefused("Plan checkpoint changed while verifying the amendment")
    archive = brief_dir / f"plan-checkpoint.before-amendment-{n}.json"
    with archive.open("xb") as stream:
        stream.write(original)                           # original history is kept, never overwritten
    from core.trace import atomic_write_text
    atomic_write_text(path, json.dumps(doc, ensure_ascii=False))
    return archive


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--brief-dir", type=Path, required=True)
    ap.add_argument("--amendments", type=Path, required=True)
    ap.add_argument("--fps", default="30/1")
    a = ap.parse_args()
    archive = amend_checkpoint(a.brief_dir, json.loads(a.amendments.read_text(encoding="utf-8")), fps=a.fps)
    print(json.dumps({"amended": str(a.brief_dir / "plan-checkpoint.json"), "original": str(archive)}))


if __name__ == "__main__":
    main()
