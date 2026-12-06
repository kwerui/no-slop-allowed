"""Audit or resume an existing cut with one locally edited motion asset."""
import argparse
import asyncio
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
import json
import os
from types import SimpleNamespace

from agent.cli import configure_structured_hape
from agent.planner import read_brief
from core import execution, final_cut
from core.admission import admit_live, exposure_bound
from core.analyzers import GatewayVLM, VLM_ENDPOINT
from core.config import ExecutionConfig
from core.entry import execute, prepare
from core.evaluation import EVALUATOR_VERSION, Question, plan_hash
from core.fileops import sha256_file
from core.providers import ProviderGateway, SyncGateway
from core.resume_migration import _provider_evidence, validate
from core.schemas import CheckResult, EvaluationReport, MediaAsset, Plan
from core.trace import atomic_write_text
from creative.media import inspect_media, process
from creative.production import (AssetRejected, evaluation_intent, interval_check, revision_scope,
    selected_interval_start, shot_recovery_scopes, staging_judge_stages, validate_report, verify_interval_ending)
from creative.evaluation_adapter import asset_evaluator
from creative.route_selection import select, staging_judge_route, validate_paid_routes
from creative.shot_direction import delivery_windows
from creative.prompt_engine.session import HapeSession, preflight
from rendering.rational import parse_fps
from rendering.render import video_source_filters
from rendering.tools import media_arg, require_tool


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def checked_path(spec):
    path = Path(spec["path"]).resolve(strict=True)
    if sha256_file(path) != spec["sha256"]:
        raise ValueError(f"Approved input changed: {path.name}")
    return path


class OfflineTransport:
    paid = True


class EditedClipVLM(GatewayVLM):
    """Request temporal evidence explicitly and show the actual end of the approved edit."""

    DEFORMATION_QUESTION = ("Is a critical deformation visibly present in these frames, such as extra or missing "
        "digits, warping, melting, or objects merging? Return holds=true only for a visible defect, "
        "holds=false when none is visible, and null when the images are insufficient.")

    def __init__(self, gateway, *, ending_frame, cost_estimate_usd):
        super().__init__(gateway,cost_estimate_usd=cost_estimate_usd)
        self.ending_frame = ending_frame

    def _ask(self, image_paths, statements, context, deadline=None):
        if len(image_paths) > 1:
            context += (
                ' For the subject-action answer, extend the JSON answer object with two required keys: '
                '`subject_motion` (true, false, or null) and `frame_range` ([first,last] of the complete action '
                'using the listed zero-based frame indices, or null). Include both keys even when uncertain. '
                'An affirmative action requires subject_motion=true and a valid two-frame range. '
                'Judge the ending against the actual last image. Use earlier images for any required preceding '
                'action. Apply the specified spatial relation literally when checking the final pose.'
            )
        answers = super()._ask(image_paths,statements,context,deadline)
        for ident, prompt in statements:
            if prompt == self.DEFORMATION_QUESTION and (answer := answers.get(ident)):
                # The shared parser expects holds=true for a clean clip. This
                # question asks about the presence of a defect with positive polarity.
                if type(answer.get("holds")) is bool:
                    answers[ident] = {**answer,"holds":not answer["holds"]}
        return answers

    def inspect_frames(self, frames, questions, *, deadline=None):
        if len(frames) > 1:
            if frames[-2][0] >= self.ending_frame[0]:
                raise ValueError("Exact ending must follow all earlier samples")
            frames = [*frames[:-1],self.ending_frame]
        questions = [replace(q,prompt=self.DEFORMATION_QUESTION) if q.question_id.startswith("deformation:")
                     else q for q in questions]
        return super().inspect_frames(frames,questions,deadline=deadline)


def reconcile_cache(path, stages):
    """Move cache entries of explicitly admitted regeneration stages out of the reusable inventory. The removed
    rows and the prior cache hash are written to a receipt beside the cache; nothing else changes."""
    from datetime import datetime, timezone
    if not stages or not path.is_file():
        return None
    doc = load(path)
    keep = [a for a in doc.get("assets",[]) if (a.get("shot_id"),a.get("stage")) not in stages]
    superseded = [a for a in doc.get("assets",[]) if (a.get("shot_id"),a.get("stage")) in stages]
    if not superseded:
        return None
    before = sha256_file(path)
    receipt = path.parent/f"cache-reconciliation-{before[:16]}.json"
    atomic_write_text(receipt,json.dumps({"operation":"admitted_regeneration","stages":sorted(map(list,stages)),
        "cache_sha256_before":before,"superseded_assets":superseded,
        "at":datetime.now(timezone.utc).isoformat(timespec="seconds")},indent=1))
    atomic_write_text(path,json.dumps({**doc,"assets":keep},ensure_ascii=False))
    return receipt


def apply_overlay_layout(data: dict, layout: dict) -> None:
    """Give concurrent overlays of one deterministic card distinct vertical slots; nothing else may change."""
    sid, ys, why = layout["shot_id"], layout["y_fractions"], layout.get("justification", "")
    shot = next((s for s in data["shots"] if s["shot_id"] == sid), None)
    ids = [o["overlay_id"] for o in (shot or {}).get("overlays", [])]
    if (shot is None or shot.get("modality") not in {"title_card", "motion_graphic"} or len(ids) < 2 or set(ys) != set(ids)
            or not isinstance(why, str) or not why.strip()
            or any(isinstance(y, bool) or not isinstance(y, (int, float)) or not .1 <= y <= .9 for y in ys.values())
            or len(set(ys.values())) != len(ids)):
        raise ValueError(f"{sid}: overlay layout must give every overlay of a deterministic card its own bounded slot")
    cp = data["creative_planning"]
    if any(r["shot_id"] == sid and r.get("kind") == "overlay_layout" for r in cp.get("shot_amendments", [])):
        raise ValueError(f"{sid}: overlay layout already amended")
    before = {o["overlay_id"]: o.get("y_fraction") for o in shot["overlays"]}
    for o in shot["overlays"]:
        o["y_fraction"] = float(ys[o["overlay_id"]])
    # The typed plan is recompiled from the selected concept at launch: place the same overlays there too.
    for shots in (cp["selected_concept"]["shots"], cp["shots"]):
        spec = next(s for s in shots if s["shot_id"] == sid)
        if [o["text"] for o in spec["overlays"]] != [o["text"] for o in shot["overlays"]]:
            raise ValueError(f"{sid}: overlay copy differs between the typed plan and its planning metadata")
        for o, typed in zip(spec["overlays"], shot["overlays"]):
            o["y_fraction"] = typed["y_fraction"]
    from creative.planning import compile_instructions
    concept_shot = next(s for s in cp["selected_concept"]["shots"] if s["shot_id"] == sid)
    next(s for s in cp["shots"] if s["shot_id"] == sid)["instructions"] = compile_instructions(
        cp["selected_concept"], concept_shot)
    cp.setdefault("shot_amendments", []).append({"shot_id": sid, "kind": "overlay_layout",
        "justification": why.strip(), "before": before, "after": {k: float(v) for k, v in ys.items()}})


class EditedResume:
    def __init__(self, manifest):
        self.root = Path(manifest["run_root"])
        self.brief = read_brief(checked_path(manifest["brief"]))
        self.migration = checked_path(manifest["migration"])
        self.audit = load(self.migration)
        # Approved keyframes of shots amended to held stills: reused as audited media (no new generation) and
        # re-evaluated against the still's current intent (their earlier verdicts are not carried over).
        self.still_keyframes = list(manifest.get("still_keyframes", []))
        # Explicitly admitted targeted regenerations ({"shot_id", "stage"}): quoted as new generation, their stale
        # cache entries are reconciled out of the inventory (recorded), and their saved answers are not free replays.
        self.regenerate = {(r["shot_id"], r["stage"]) for r in manifest.get("regenerate", [])}
        # Layout-only placement of concurrent deterministic overlays ({"shot_id", "y_fractions": {overlay_id: y},
        # "justification"}): the compiled plan put them all in one default slot. Copy, timing and size are unchanged.
        self.overlay_layout = manifest.get("overlay_layout")
        self.binding = self.audit["new_binding"]
        self.cfg = ExecutionConfig(**{k:v for k,v in self.binding["config"].items() if k!="config_hash"})
        if self.cfg.manifest() != self.binding["config"]:
            raise ValueError("Saved execution limits no longer match this build")
        self.run_id = self.audit["run_id"]
        os.environ["SLON_CREATIVE_CONFIG"] = self.audit["new_config"]
        checked_path({"path":self.audit["new_config"],"sha256":self.binding["production_inputs"]["creative_config"]})
        checked_path(manifest["references"])
        if manifest["references"]["sha256"] != self.binding["production_inputs"]["reference_manifest"]:
            raise ValueError("Reference manifest does not match the saved journal scope")
        self.journal = self.root/".provider-journal.jsonl"
        self.out = Path(manifest["registered_receipt"])
        self.editor_video = checked_path(manifest["edited_video"])
        self.edit_hash = manifest["edited_video"]["sha256"]
        self.original = MediaAsset.model_validate(load(checked_path(manifest["source_receipt"]))["asset"])
        self.anchor = MediaAsset.model_validate(load(checked_path(manifest["anchor_snapshot"])))
        self.approved_draft = load(checked_path(manifest["wider_draft"]))
        self.edited_id = self.original.shot_id
        self.wider_id = self.approved_draft["shot_id"]
        self.source_evidence = manifest["source_receipt"]["sha256"]
        self.model = manifest["edit_operation"]
        self.anchor_evaluator = manifest["anchor_evaluator_fingerprint"]
        self.pose_review = manifest.get("endpoint_review")
        self.accepted_edit = manifest.get("accepted_edit")
        self.anchor_checkpoint = None
        if "anchor_history" in manifest:
            history = manifest["anchor_history"]
            checkpoint = checked_path(history["checkpoint"])
            previous = load(checked_path(history["migration"]))
            doc = load(checkpoint)
            if (checkpoint.parent != (self.root/self.brief.brief_id).resolve()
                    or not checkpoint.name.startswith("plan-checkpoint.before-amendment-")
                    or doc["run_id"] != self.run_id or previous["run_id"] != self.run_id
                    or previous["old_binding"] != self.audit["old_binding"]
                    or doc["resume_binding"] != previous["old_binding"]
                    or previous["checkpoint_sha256"] != history["checkpoint"]["sha256"]
                    or previous["current_evaluator"] != self.anchor_evaluator):
                raise ValueError("Historical anchor checkpoint is not bound to this run and evaluator")
            self.anchor_checkpoint = Plan.model_validate(doc["plan"])

    def inputs(self, plan, retained):
        if self.approved_draft["original_plan_sha256"] != plan_hash(plan):
            raise ValueError("Wider opening was prepared for a different plan")
        data = deepcopy(self.approved_draft["draft_plan"])
        draft = Plan.model_validate(data)
        if plan_hash(draft) != self.approved_draft["draft_plan_sha256"] or draft.plan_id != plan.plan_id:
            raise ValueError("Wider plan bytes or identity changed")
        for previous, current in zip(plan.shots,draft.shots,strict=True):
            if previous != current:
                raise ValueError("Wider composition must preserve Core shot intent")
        spec = lambda p: p.creative_planning["selected_concept"]["shots"]
        for previous, current in zip(spec(plan),spec(draft),strict=True):
            allowed = {"composition","materials"} if current["shot_id"]==self.wider_id and self.accepted_edit else (
                {"composition"} if current["shot_id"]==self.wider_id else set())
            if {k:v for k,v in previous.items() if k not in allowed} != {
                    k:v for k,v in current.items() if k not in allowed}:
                raise ValueError("Wider composition changed unrelated production requirements")
        for amended in data["creative_planning"]["shot_amendments"]:
            if amended["shot_id"] == self.edited_id and amended.get("kind") == "direct_staging":
                amended["kind"] = "direct_staging_superseded_by_edited_asset"
        if self.overlay_layout:
            apply_overlay_layout(data, self.overlay_layout)
        draft = Plan.model_validate(data)
        shot = next(s for s in draft.shots if s.shot_id==self.edited_id)
        if (shot.reference_ids or shot.identity_ids or self.anchor.asset_id != self.original.keyframe_asset_id
                or self.anchor.sha256 != sha256_file(self.anchor.uri)
                or list(self.original.source_hashes) != [self.anchor.sha256]
                or sha256_file(self.original.uri) != self.original.sha256):
            raise ValueError("The edited clip does not match its original approved anchor and reference scope")
        source_evidence = _provider_evidence(self.journal,self.original,self.run_id)
        _provider_evidence(self.journal,self.anchor,self.run_id)
        historical = self.anchor_checkpoint or plan
        old_shot = next(s for s in historical.shots if s.shot_id==shot.shot_id)
        historical_cp, current_cp = historical.creative_planning, plan.creative_planning
        def opening_intent(cp):
            scene = next(s for s in cp["shots"] if s["shot_id"]==shot.shot_id)
            style = {k:v for k,v in cp["selected_concept"].items() if k!="shots"}
            return ({k:v for k,v in scene.items() if k!="execution_alternatives"},style,cp["direction"])
        if historical.plan_id != plan.plan_id or old_shot != shot or opening_intent(historical_cp) != opening_intent(current_cp):
            raise ValueError("The historical anchor's opening and current shot intent differ")
        if self.anchor.evaluation_intent_hash != evaluation_intent(old_shot,historical,evaluator_fp=self.anchor_evaluator):
            raise ValueError("The source keyframe lacks its exact accepted evaluation")
        validate_report(self.anchor.evaluation,self.anchor,old_shot,historical,version=EVALUATOR_VERSION)
        rebound = {}
        for key, asset in {**retained,(self.edited_id,"keyframe"):self.anchor}.items():
            if key[0] == self.wider_id:
                continue
            owner = next(s for s in draft.shots if s.shot_id==key[0])
            rebound[key] = asset.model_copy(update={
                "evaluation":{**asset.evaluation,"plan_hash":plan_hash(draft)},
                "evaluation_intent_hash":evaluation_intent(owner,draft),
                "resume_evidence_origin":{**(getattr(asset,"resume_evidence_origin",None) or {}),
                    "original_plan_sha256":asset.evaluation["plan_hash"],"report_id":asset.evaluation["report_id"]}})
        protected = {self.edited_id} | {s["asset"]["shot_id"] for s in self.audit["retained"]} | {
            p["shot_id"] for p in self.still_keyframes}
        for sid, stage in self.regenerate:
            owner = next((s for s in draft.shots if s.shot_id==sid), None)
            stages = {"generated_video":("keyframe","motion"),"generated_still":("keyframe",)}.get(
                getattr(owner,"modality",None),())
            if stage not in stages or sid in protected or (sid,stage) in retained:
                raise ValueError(f"{sid}:{stage}: only an unprotected generated stage can be admitted for regeneration")
        if self.still_keyframes:
            cache = load(self.cache_path(draft))
            # Rows moved out of the reusable inventory by an admitted regeneration stay pinnable from their receipt.
            cache = {**cache,"assets":[*cache.get("assets",[]),*(row for receipt in sorted(
                self.cache_path(draft).parent.glob("cache-reconciliation-*.json"))
                for row in load(receipt).get("superseded_assets",[]))]}
            amended = {r["shot_id"] for r in draft.creative_planning.get("shot_amendments",[])
                       if r.get("kind") == "still_photography"}
            for pin in self.still_keyframes:
                sid = pin["shot_id"]
                owner = next((s for s in draft.shots if s.shot_id==sid), None)
                rows = [MediaAsset.model_validate(a) for a in cache["assets"]
                        if a.get("asset_id")==pin["asset_id"] and a.get("sha256")==pin["sha256"]]
                if (owner is None or owner.modality != "generated_still" or sid not in amended or not rows
                        or (sid,"keyframe") in rebound or sid in {self.edited_id}):
                    raise ValueError(f"{sid}: still keyframe pin needs a recorded still conversion and its cached asset")
                asset = rows[0]
                if (asset.shot_id != sid or asset.stage != "keyframe" or asset.validation != "PASS"
                        or sha256_file(asset.uri) != asset.sha256 or list(asset.reference_hashes)
                        or owner.reference_ids or owner.identity_ids):
                    raise ValueError(f"{sid}: pinned still keyframe bytes, stage or reference scope changed")
                evidence = _provider_evidence(self.journal,asset,self.run_id)
                rebound[(sid,"keyframe")] = asset.model_copy(update={
                    "evaluation":None,"evaluation_intent_hash":None,
                    "resume_evidence_origin":{"operation":"still_photography_reuse","asset_id":asset.asset_id,
                        "sha256":asset.sha256,"provider_attempt":evidence,
                        "prior_report_id":(asset.evaluation or {}).get("report_id")}})
        motion = self.original.model_copy(update={
            "uri":str(self.editor_video),"sha256":self.edit_hash,"asset_id":"edited_"+self.edit_hash[:20],
            "parent_asset_id":self.original.asset_id,"provider_request_id":None,"actual_model":None,
            "attempt_ids":[],"cache_key":None,"validation":"NOT_VERIFIED","evaluation":None,"prompt_provenance":{},
            "resume_evidence_origin":{"operation":self.model,"source_asset_id":self.original.asset_id,
                "source_sha256":self.original.sha256,"source_receipt_sha256":self.source_evidence,
                "source_provider_attempt":source_evidence,"source_provider_request_id":self.original.provider_request_id}})
        return draft, shot, rebound, motion

    def quote(self, plan, retained, motion, deadline, gateway, *, settle_at_launch=False):
        # An undecided request with a provider ID is settled at launch from its saved response or the provider's
        # status/result (never resubmitted). Only the no-call quote may list it instead of refusing.
        pending = [a for a in gateway.attempts if a.state=="unknown" and a.provider_request_id]
        if any(a.state=="submitted" or a.state=="unknown" and not (settle_at_launch and a in pending)
               for a in gateway.attempts):
            raise ValueError("Resolve unsettled requests before launching the edited cut")
        routes = select(plan,deadline)
        generated = [s for s in plan.shots if s.modality in {"generated_video","generated_still"}]
        pinned = set(retained) | {(motion.shot_id,motion.stage)}
        repairs,refresh = shot_recovery_scopes(plan,generated)
        refresh -= {sid for sid,stage in pinned if stage=="keyframe"}
        rows = validate_paid_routes(plan,routes,generated,deadline,repair_shots=repairs,refresh_shots=refresh,
                                    cached_stages=sorted(pinned))
        for key, asset in {**retained,(motion.shot_id,motion.stage):motion}.items():
            route = routes.get(":".join(key),routes.get(key[1]))
            if asset.requested_model != route.endpoint or asset.model_qualification_sha256 != route.qualification_sha256:
                raise ValueError("Retained media no longer uses its approved route")
        hape = HapeSession.open(config=self.cfg,brief=self.brief,plan=plan,run_id=self.run_id,
                                staging_judge_route=staging_judge_route(self.cfg.planning_model))
        trunk = next(s for s in generated if s.shot_id==self.wider_id)
        for stage in ("keyframe","motion") if trunk.modality=="generated_video" else ("keyframe",):
            preflight(hape,plan=plan,shot=trunk,stage=stage,route=routes[f"{self.wider_id}:{stage}"])
        prices = rows["evaluation_prices"]
        review = [] if self.accepted_edit else [{"kind":"upload","route":"upload","count":1 if self.pose_review else 7,"usd_each":prices["upload"]},
                  {"kind":"evaluation","route":VLM_ENDPOINT,"count":1 if self.pose_review else 2,"usd_each":prices[VLM_ENDPOINT]}]
        # Cold creative and final-cut allowance for every permitted cut, even
        # though protected-asset reuse and scoped correction can execute less.
        verifications = hape.exposure([],staging_judge_stages(plan,refresh))
        if verifications["usd_bound"] is None:
            raise ValueError("HAPE staging has no verified price")
        judge_rows = [{"kind":item["kind"],"route":item["route"],"count":item["requests"],
                      "usd_each":item["usd_bound"]/item["requests"]} for item in verifications["items"]]
        quote = exposure_bound(review + [
            {**item,"count":item["count"]*(self.cfg.max_rounds+1)}
            for item in [*rows["request_items"],*judge_rows]])
        remaining = SimpleNamespace(paid_authorized=self.cfg.paid_authorized,
            max_spend_usd=self.cfg.max_spend_usd-gateway.spent_usd(),
            max_requests=self.cfg.max_requests-gateway.admitted_requests,max_call_usd=self.cfg.max_call_usd)
        decision = admit_live(quote,remaining)
        if not decision["admitted"] or not self.cfg.uploads_authorized:
            raise ValueError(f"Continuation not admitted: {decision['reasons']}")
        out = {"existing_spend":gateway.spent_usd(),"existing_requests":gateway.admitted_requests,
               "remaining_usd":remaining.max_spend_usd,"review":exposure_bound(review),"continuation":quote}
        if pending and settle_at_launch:
            out["settle_at_launch"] = [{"attempt_id":a.attempt_id,"operation":a.operation,
                                        "cost_at_risk_usd":a.cost_at_risk_usd} for a in pending]
        return out, prices

    def prior_ending_failure(self, plan, motion):
        path = self.out.with_suffix(".evaluation.json")
        if not path.is_file():
            return None
        report = load(path)
        if not (report.get("subject_sha256")==motion.sha256 and report.get("plan_hash")==plan_hash(plan)
                and report.get("evaluator_version")==EVALUATOR_VERSION):
            return None
        return next((check for check in report.get("checks",())
                     if check["check_id"]==f"end_state:{motion.shot_id}" and check["mandatory"]
                     and check["state"]=="FAIL" and check.get("observed",{}).get("last_frame_sha256")),None)

    def endpoint_basis(self, plan, shot, motion):
        spec = self.pose_review
        if spec["full_end_state"] != shot.end_state or not spec["terminal_pose"].strip():
            raise ValueError("Endpoint review is not scoped to the original ending")
        report = EvaluationReport.model_validate(load(checked_path(spec["prior_evaluation"])))
        try:
            validate_report(report,motion,shot,plan,version=EVALUATOR_VERSION)
        except AssetRejected as rejection:
            required = {f"end_state:{shot.shot_id}"}
            if rejection.missing or {c.check_id for c in report.blocking} != required:
                raise ValueError("Endpoint-only review requires a prior report with just the ending blocked") from rejection
        else:
            raise ValueError("Expected the preserved ending failure")
        checks = {c.check_id:c for c in report.checks}
        action = checks[f"action:{shot.shot_id}"]
        ending = checks[f"end_state:{shot.shot_id}"]
        if action.state!="PASS" or not action.evidence or not action.observed.get("action_range_s") or (
                ending.state!="FAIL" or not ending.observed.get("last_frame_sha256")):
            raise ValueError("Complete-action evidence or exact prior ending is unavailable")
        return report,ending

    def reuse_accepted_edit(self, plan, shot, motion):
        proof = self.accepted_edit
        historical = Plan.model_validate(load(checked_path(proof["plan"])))
        saved = MediaAsset.model_validate(load(checked_path(proof["registration"])))
        old_shot = next(s for s in historical.shots if s.shot_id==shot.shot_id)
        old_spec = next(s for s in historical.creative_planning["shots"] if s["shot_id"]==shot.shot_id)
        new_spec = next(s for s in plan.creative_planning["shots"] if s["shot_id"]==shot.shot_id)
        if (historical.plan_id!=plan.plan_id or old_shot!=shot or old_spec!=new_spec
                or saved.asset_id!=motion.asset_id or saved.sha256!=motion.sha256
                or sha256_file(saved.uri)!=motion.sha256 or saved.parent_asset_id!=motion.parent_asset_id
                or saved.keyframe_asset_id!=motion.keyframe_asset_id or saved.source_hashes!=motion.source_hashes
                or saved.validation!="PASS"
                or saved.evaluation_intent_hash!=evaluation_intent(old_shot,historical)):
            raise ValueError("The accepted edited asset, anchor or shot intent changed")
        report = validate_report(saved.evaluation,saved,old_shot,historical,version=EVALUATOR_VERSION)
        exact = next((c for c in report.checks if c.check_id==f"end_state:usable_interval@{shot.shot_id}"),None)
        if exact is None or not (exact.state=="PASS" and exact.observed.get("source_sha256")==saved.sha256
                and exact.observed.get("frame_sha256") and exact.observed.get("fps")=="30"
                and exact.observed.get("source_tick")==round(shot.duration_s*30)-1):
            raise ValueError("Accepted edited asset lacks the exact delivered-ending evidence")
        updated = report.model_copy(update={"plan_hash":plan_hash(plan)})
        return saved.model_copy(update={"evaluation":updated.model_dump(mode="json"),
            "evaluation_intent_hash":evaluation_intent(shot,plan),
            "resume_evidence_origin":{**saved.resume_evidence_origin,"original_plan_sha256":report.plan_hash,
                                      "report_id":report.report_id}})

    async def review_pose(self, plan, shot, retained, motion, fps, ticks, frame, deadline, vlm):
        report, prior = self.endpoint_basis(plan,shot,motion)
        digest = sha256_file(frame)
        if prior.observed != {"last_frame_sha256":digest,"last_frame_tick":ticks-1}:
            raise ValueError("Extracted last frame does not match the original endpoint evidence")
        exact_id = f"end_state:usable_interval@{shot.shot_id}"
        question = Question(exact_id,"action",self.pose_review["terminal_pose"],shot.shot_id)
        from core.evaluation import _ask
        from creative.media import offload
        from functools import partial
        checks, _ = await offload(partial(_ask,vlm.inspect_frames),deadline=deadline,
            operation="creative.edited_resume.pose",subject=[(float((ticks-1)/fps),frame)],
            questions=[question],suggestion_for=lambda q:None,label="exact ending pose",pass_deadline=True)
        if sha256_file(frame)!=digest or sha256_file(motion.uri)!=motion.sha256:
            raise ValueError("Endpoint review inputs changed")
        exact = checks[0].model_copy(update={"observed":{"frame_sha256":digest,"source_sha256":motion.sha256,
            "source_tick":ticks-1,"fps":str(fps),"prior_report_id":report.report_id}})
        ending = CheckResult(check_id=prior.check_id,family=prior.family,state=exact.state,mandatory=True,
            shot_ids=[shot.shot_id],reason=exact.reason,method=exact.method,evidence=exact.evidence,
            observed={"last_frame_sha256":digest,"last_frame_tick":ticks-1,"prior_report_id":report.report_id})
        remaining = [c for c in report.checks if c.check_id not in {ending.check_id,exact_id}]
        report = report.model_copy(update={"checks":[*remaining,ending,exact]})
        report = interval_check(shot,motion.metadata["duration_s"],report,fps=float(fps),delivery_ticks=ticks)
        atomic_write_text(self.out.with_suffix(".evaluation.json"),report.model_dump_json(indent=2))
        validate_report(report,motion,shot,plan,version=EVALUATOR_VERSION)
        if selected_interval_start(shot,report)!=0:
            raise ValueError("Endpoint evidence applies only to this full-length edit")
        return report

    def cache_path(self, plan):
        from creative.media import fingerprint
        return (self.root/self.brief.brief_id/"work"/self.run_id/
                ("creative-"+fingerprint([plan.plan_id,None,None])[:20])/"production.json")

    def admit_regeneration(self, plan, gateway):
        """Make production's own resume admission agree with the quote: an admitted stage is not cached or free."""
        gateway.regeneration_admitted = frozenset(f"creative.{stage}:{sid}" for sid,stage in self.regenerate)
        return reconcile_cache(self.cache_path(plan), self.regenerate)

    async def prepare_resume(self, *, plan, retained, run_id, deadline, gateway):
        if run_id != self.run_id:
            raise ValueError("Existing run ID changed")
        plan,shot,retained,motion = self.inputs(plan,retained)
        if self.regenerate:
            self.admit_regeneration(plan,gateway)
        if self.prior_ending_failure(plan,motion):
            raise ValueError("The exact ending of the approved edit already failed. Review a different edit before spending.")
        await gateway.reconcile_unresolved(deadline, states=("unknown",))
        quote,prices = self.quote(plan,retained,motion,deadline,gateway)
        print(json.dumps({k:v for k,v in quote.items() if k!="continuation"}),flush=True)
        if self.accepted_edit:
            retained[(shot.shot_id,"motion")] = self.reuse_accepted_edit(plan,shot,motion)
            return plan,retained
        media = await inspect_media(motion.uri,"video",deadline=deadline)
        if media["sha256"] != motion.sha256 or media["duration_s"] != shot.duration_s or media["fps"]!="30/1":
            raise ValueError("The edited input must match the exact delivery window and clock")
        fps = parse_fps(media["fps"])
        ticks, clear, handle = delivery_windows(plan,fps)[shot.shot_id]
        if ticks/fps != media["duration_s"] or clear or handle:
            raise ValueError("The edited input no longer covers the full unobscured delivery window")
        motion = motion.model_copy(update={"metadata":media})
        end_time = float((ticks-1)/fps)
        frame = self.out.parent/f"edited-clip-last-{motion.sha256}.png"
        filters = [*video_source_filters(0,fps),f"select='eq(n,{ticks-1})'","scale=768:-2"]
        frame.unlink(missing_ok=True)
        await process([require_tool("ffmpeg"),"-nostdin","-v","error","-y","-i",media_arg(Path(motion.uri)),
            "-frames:v","1","-vf",",".join(filters),media_arg(frame)],
            deadline.admit("creative.edited_resume.ending",min_s=.1,cap_s=15),deadline=deadline)
        if not frame.is_file() or sha256_file(motion.uri) != motion.sha256:
            raise ValueError("Could not decode the exact last delivery frame for edited-clip review")
        ending_digest = sha256_file(frame)
        ctx = execution.RunContext(run_id=run_id,deadline=deadline,gateway=gateway,loop=asyncio.get_running_loop())
        with execution.bind(ctx):
            allowance = final_cut.Allowance(prices,{("eval","upload"):7,("eval",VLM_ENDPOINT):2},quote["review"])
            with final_cut.stage(allowance):
                vlm = EditedClipVLM(SyncGateway.current(),ending_frame=(end_time,frame),
                                    cost_estimate_usd=prices[VLM_ENDPOINT])
                from core.evaluation import Analyzers
                if self.pose_review:
                    report = await self.review_pose(plan,shot,retained,motion,fps,ticks,frame,deadline,vlm)
                    motion = motion.model_copy(update={"validation":"PASS","evaluation":report.model_dump(mode="json"),
                        "evaluation_intent_hash":evaluation_intent(shot,plan)})
                    atomic_write_text(self.out,motion.model_dump_json(indent=2))
                    retained[(shot.shot_id,"motion")] = motion
                    return plan,retained
                report = await asset_evaluator(Analyzers(inspect_frames=vlm.inspect_frames))(
                    asset=motion,shot=shot,plan=plan,deadline=deadline)
                if sha256_file(frame) != ending_digest:
                    raise ValueError("Exact last delivery frame changed during review")
                report = report.model_copy(update={"checks":[
                    check.model_copy(update={"observed":{**check.observed,"last_frame_sha256":ending_digest,
                        "last_frame_tick":ticks-1}}) if check.check_id==f"end_state:{shot.shot_id}" else check
                    for check in report.checks]})
                report = interval_check(shot,media["duration_s"],report,fps=float(fps),delivery_ticks=ticks)
                try:
                    validate_report(report,motion,shot,plan,version=EVALUATOR_VERSION)
                    start = selected_interval_start(shot,report)
                    report = await verify_interval_ending(asset=motion,report=report,start=start,shot=shot,
                        ticks=ticks,fps=fps,analyzer=vlm.inspect_frames,
                        root=self.out.parent,deadline=deadline)
                    validate_report(report,motion,shot,plan,version=EVALUATOR_VERSION)
                finally:
                    atomic_write_text(self.out.with_suffix(".evaluation.json"),report.model_dump_json(indent=2))
        motion = motion.model_copy(update={"validation":"PASS","evaluation":report.model_dump(mode="json"),
                                          "evaluation_intent_hash":evaluation_intent(shot,plan)})
        atomic_write_text(self.out,motion.model_dump_json(indent=2))
        retained[(shot.shot_id,"motion")] = motion
        return plan,retained

    async def run(self):
        if not os.environ.get("FAL_KEY"):
            raise ValueError("FAL_KEY must be set in the operator's shell")
        setup = prepare(self.cfg,journal=self.journal,require_live_planner=True)
        configure_structured_hape(setup)
        render = setup.modules.render
        protected = {self.edited_id} | {s["asset"]["shot_id"] for s in self.audit["retained"]
                                        if s["asset"]["shot_id"]!=self.wider_id} | {
                        p["shot_id"] for p in self.still_keyframes}
        async def scoped_render(**kw):
            if kw.get("parent") is not None:
                scope = revision_scope(kw["plan"],kw["feedback"],kw["parent"])
                if any({"keyframe","motion"} & scope.get(sid,set()) for sid in protected):
                    raise ValueError("Autonomous repair attempted to regenerate a protected retained shot")
            return await render(**kw)
        setup.modules.render = scoped_render
        result = await execute(self.brief,setup,self.root,resume=True,
            resume_binding=self.binding["production_inputs"],resume_migration=self.migration,
            resume_preparation=self.prepare_resume)
        print(json.dumps(asdict(result),default=str),flush=True)
        return 0 if result.state=="ACCEPTED" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--execute",action="store_true",help="authorize the existing journal's priced evaluation and production")
    args = parser.parse_args()
    run = EditedResume(load(args.manifest))
    if args.execute:
        return asyncio.run(run.run())
    gateway = ProviderGateway(OfflineTransport(),journal=run.journal,spending=run.cfg.spending())
    gateway.load_journal_if_present()
    directory = run.root/run.brief.brief_id
    data,retained = validate(run.migration,directory,run.binding,load(directory/"traces.json"))
    plan,shot,retained,motion = run.inputs(Plan.model_validate(data),retained)
    from creative.planning import ensure_generation_ready
    ensure_generation_ready(plan, executor="modality-aware-v2")    # what the paid resume checks next
    if run.accepted_edit:
        run.reuse_accepted_edit(plan,shot,motion)
    elif run.pose_review:
        run.endpoint_basis(plan,shot,motion)
    quote,_ = run.quote(plan,retained,motion,run.cfg.deadline(),gateway,settle_at_launch=True)
    if run.regenerate:
        # Simulate production's own admission inventory after the paid-path reconciliation (on a copy).
        import shutil, tempfile
        from creative.production import _cached_stages
        gateway.regeneration_admitted = frozenset(f"creative.{st}:{sid}" for sid,st in run.regenerate)
        free = {(op.split(":",1)[1],op.split(":",1)[0].split(".",1)[1]) for op in gateway.persisted_operations()
                if op.startswith(("creative.keyframe:","creative.motion:"))}
        with tempfile.TemporaryDirectory() as scratch:
            copy = Path(scratch)/"production.json"
            shutil.copy(run.cache_path(plan),copy)
            reconcile_cache(copy,run.regenerate)
            generated = [s for s in plan.shots if s.modality in {"generated_video","generated_still"}]
            cached = set(_cached_stages(cache_path=copy,generated=generated,
                                        refs_by_shot={s.shot_id:[] for s in generated}))
        if run.regenerate & (cached | free):
            raise ValueError(f"Admitted regeneration still counted as cached/free: {sorted(run.regenerate & (cached|free))}")
        quote["admitted_regeneration"] = sorted(map(list,run.regenerate))
    if failure := run.prior_ending_failure(plan,motion):
        print(json.dumps({"admitted":False,"blocked_on":failure["check_id"],
                          "reason":"Exact ending already failed for these bytes; a different approved edit is required."},
                         indent=2))
        return 1
    print(json.dumps(quote,indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

