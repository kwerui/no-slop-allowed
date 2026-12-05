"""HAPE production preparation (H4/H5): the single entry point `creative.production.render` uses when HAPE is on.

`HapeSession.open` builds and validates one IntentManifest per plan from the existing Brief/Plan (no competing
truth). `prepare` returns a verified, compiled request for one shot stage:

- initial stage: deterministic structure from the canonical concept, optionally one priced Gateway expansion
  (bounded revisions), then verification; a non-PASS blocks the stage (no fallback to the legacy prompt);
- targeted repair: Core's RepairTarget is bound to the measured evidence and a deterministic patch is applied to
  the parent's exact prompt version (`repair.py`, `patch.py`);
- dependent/unchanged stage: the parent's exact prompt version is re-verified and re-compiled (e.g. motion after
  a keyframe repair gets the new anchor, not a new prompt).

Every version, verification, patch and compiled request is written to the immutable prompt history and the
returned provenance binds them to the generated media and its evaluation. No provider call happens here except
through the shared Gateway inside `expand_prompt` / `verify_semantic`, both priced.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from core.lineage import canonical_hash

from . import history
from .compiler import COMPILER_VERSION, CompileBlocked, compile_prompt, preflight_request
from .expand import ExpandRoute, ExpansionFailed, HapeDisabled, expand_prompt, structure_prompt
from .intent import extract_atoms, validate_intent_manifest
from .patch import PatchRejected, apply_patch
from .profiles import ModelProfile, profile_for
from .repair import NoAdmissiblePatch, bind_target, propose_patch
from .schemas import CompiledPrompt, IntentManifest, IntentVerification, PromptPatch, PromptVersion
from .templates import TEMPLATE_VERSION
from .verify import JudgeRoute, verify_deterministic, verify_semantic

HISTORY_DIR = "hape-history"
NOT_REVISABLE = ("no verified price", "needs the approved anchor", "no prompt expansion", "not a generation stage",
                 "did not succeed")


class HapeBlocked(ValueError):
    """The stage cannot be prepared with verified intent; nothing is generated and the parent stays."""


@dataclass(frozen=True)
class HapeSession:
    config: Any
    intent: IntentManifest
    run_id: str
    run_scope: str
    expand_route: ExpandRoute | None = None
    judge_route: JudgeRoute | None = None
    # Semantic judge used ONLY to verify a declared same-intent execution staging; ordinary structured
    # preparation stays deterministic (judge_route None) even when this is configured.
    staging_judge_route: JudgeRoute | None = None
    profiles: Mapping[str, ModelProfile] = field(default_factory=lambda: MappingProxyType({}))

    @classmethod
    def open(cls, *, config, brief, plan, run_id: str, run_scope: str | None = None, approved_sources=(),
             expand_route: ExpandRoute | None = None, judge_route: JudgeRoute | None = None,
             staging_judge_route: JudgeRoute | None = None,
             profiles: Mapping[str, ModelProfile] | None = None) -> "HapeSession":
        if config is None or getattr(config, "hape_enabled", False) is not True:
            raise HapeDisabled("HAPE requested but ExecutionConfig.hape_enabled is not true; the recovery path "
                               "runs unchanged only when HAPE is not requested")
        intent = extract_atoms(brief, plan, approved_sources=approved_sources)
        validate_intent_manifest(intent, brief=brief, plan=plan)
        bad = [k for k, p in (profiles or {}).items() if f"{p.endpoint}|{p.stage}" != k]
        if bad:
            raise ValueError(f"profile overrides must be keyed 'endpoint|stage': {bad}")
        return cls(config=config, intent=intent, run_id=run_id, run_scope=run_scope or run_id,
                   expand_route=expand_route, judge_route=judge_route,
                   staging_judge_route=staging_judge_route, profiles=MappingProxyType(dict(profiles or {})))

    def admit(self, plan) -> None:
        if self.intent.plan_sha256 != canonical_hash(plan):
            raise HapeBlocked("HAPE intent was extracted for a different plan; reopen the session")

    @property
    def staging_judge(self) -> JudgeRoute | None:
        return self.staging_judge_route or self.judge_route

    def exposure(self, shot_stages: list[tuple[str, str]], staging: list[tuple[str, str]] = ()) -> dict:
        """Worst-case extra LLM requests/USD for these generation stages with the routes this session has.
        `staging`: (shot, stage) preparations of a declared execution staging, each verified by one judge call."""
        from .budget import hape_exposure
        return hape_exposure(shot_stages, config=self.config,
                             expand_usd=self.expand_route.cost_estimate_usd if self.expand_route else None,
                             judge_usd=self.judge_route.cost_estimate_usd if self.judge_route else None,
                             with_expand=self.expand_route is not None, with_judge=self.judge_route is not None,
                             staging=len(staging) if self.staging_judge is not None else 0,
                             staging_usd=self.staging_judge.cost_estimate_usd if self.staging_judge else None)

    def profile(self, endpoint: str, stage: str) -> ModelProfile:
        return self.profiles.get(f"{endpoint}|{stage}") or profile_for(endpoint, stage)


@dataclass(frozen=True)
class Prepared:
    version: PromptVersion
    verification: IntentVerification
    compiled: CompiledPrompt
    mode: str                                   # structured | expanded | patched | reused
    patch: PromptPatch | None = None
    refs: tuple = ()

    def cache_identity(self) -> dict:
        return {"intent": self.version.intent_sha256, "prompt": self.version.content_hash(),
                "verification": self.verification.content_hash(), "compiled": self.compiled.fingerprint,
                "profile": self.compiled.profile_sha256, "schema": self.compiled.schema_sha256,
                "template": TEMPLATE_VERSION, "compiler": COMPILER_VERSION}

    def provenance(self) -> dict:
        return {**self.cache_identity(), "mode": self.mode, "shot_id": self.version.shot_id,
                "stage": self.version.stage, "parent_prompt": self.version.parent_hash,
                "patch": self.patch.content_hash() if self.patch else None,
                "defect_ids": list(self.patch.defect_ids) if self.patch else [],
                "profile_id": self.compiled.profile_id, "endpoint": self.compiled.endpoint,
                "limitations": list(self.compiled.limitations),
                "history": [{"kind": r.kind, "content_hash": r.content_hash, "relpath": r.relpath} for r in self.refs]}


def merge_arguments(route_arguments: Mapping, compiled: CompiledPrompt, endpoint: str) -> dict:
    """Compiled parameters may add documented fields but never override an approved route value."""
    if compiled.endpoint != endpoint:
        raise HapeBlocked(f"compiled for {compiled.endpoint}, route is {endpoint}")
    args = dict(route_arguments)
    for key, value in compiled.parameters.items():
        if key in args and args[key] != value:
            raise HapeBlocked(f"compiled parameter {key}={value!r} conflicts with the approved route value {args[key]!r}")
        args[key] = value
    args["prompt"] = compiled.prompt_text
    return args


def _duration(route, stage: str) -> float | None:
    if stage != "motion" or "duration" not in route.arguments:
        return None
    try:
        from creative.routes import route_duration_s
        return route_duration_s(route.arguments)
    except (TypeError, ValueError):
        raise HapeBlocked("motion route duration is not numeric") from None


def preflight(session: HapeSession, *, plan, shot, stage: str, route, alternative=None) -> None:
    """BUG-27: the deterministic part of `prepare` for one generation stage, run for every stage before the first
    paid submission so a stage that can never compile stops the run while nothing has been spent. Checks the
    profile, pinned schema, generation duration, route-parameter compatibility and request shape, and that the
    deterministic intent verification of the structured prompt does not already FAIL."""
    where = f"{shot.shot_id}:{stage} preflight"
    try:
        profile = session.profile(route.endpoint, stage)
        version = structure_prompt(intent=session.intent, plan=plan, shot=shot, stage=stage, config=session.config,
                                   run_id=session.run_id, endpoint=route.endpoint, alternative=alternative)
        params = preflight_request(version=version, shot=shot, stage=stage, profile=profile,
                                   generation_duration_s=_duration(route, stage))
    except (CompileBlocked, ExpansionFailed, ValueError) as e:
        raise HapeBlocked(f"{where}: {e}") from e
    clash = {k: (v, route.arguments[k]) for k, v in params.items() if k in route.arguments and route.arguments[k] != v}
    if clash:
        raise HapeBlocked(f"{where}: compiled parameters conflict with the approved route: {clash}")
    det = verify_deterministic(version, session.intent, plan=plan, shot=shot)
    if det.state == "FAIL":
        failed = [c.check_id for c in det.checks if c.state == "FAIL"]
        required = {a.atom_id for a in session.intent.atoms if a.mandatory}
        failed.extend(f"{v.atom_id}: {v.reason}" for v in det.verdicts
                      if v.atom_id in required and v.verdict in {"MISSING", "CONTRADICTED"})
        raise HapeBlocked(f"{where}: deterministic intent verification FAIL: " + ", ".join(failed)[:400])


def _versions(store: Path, shot_id: str, stage: str) -> list[dict]:
    return [e for e in history.index(store) if e["kind"] == "version" and e.get("shot_id") == shot_id
            and e.get("stage") == stage]


async def prepare(session: HapeSession, *, plan, shot, stage: str, route, anchor_sha256: str | None, gateway, deadline,
                  workdir, parent_version: PromptVersion | None = None, repair_target=None, evidence=None,
                  delivery_cue: str = "", alternative=None) -> Prepared:
    store = Path(workdir).resolve() / HISTORY_DIR
    cfg = session.config
    refs, patch = [], None
    if alternative is not None:
        if session.staging_judge is None or parent_version is not None:
            raise HapeBlocked("execution staging needs admitted semantic verification of the original shot")
        version = structure_prompt(intent=session.intent, plan=plan, shot=shot, stage=stage, config=cfg,
                                   run_id=session.run_id, endpoint=route.endpoint, delivery_cue=delivery_cue,
                                   alternative=alternative)
        mode = "structured_staging"
    elif parent_version is not None and repair_target is not None:
        if evidence is None:
            raise HapeBlocked("prompt repair needs the bound evaluation evidence; remeasure first")
        repairs = sum(1 for v in history.lineage(parent_version.content_hash(), workdir=store) if v.parent_hash)
        if repairs >= cfg.hape_max_prompt_repairs_per_shot:
            raise HapeBlocked(f"{shot.shot_id}:{stage} reached hape_max_prompt_repairs_per_shot "
                              f"({cfg.hape_max_prompt_repairs_per_shot})")
        tried = history.rejected_versions(store, shot.shot_id, stage) - {parent_version.content_hash()}
        try:
            bound = bind_target(repair_target, evidence, shot_id=shot.shot_id, stage=stage)
            patch = propose_patch(parent_version, plan=plan, shot=shot, target=bound, report=evidence)
            version = apply_patch(parent_version, patch, intent=session.intent, plan=plan, repair_target=bound,
                                  evidence_report=evidence, rejected_hashes=tried)
        except (NoAdmissiblePatch, PatchRejected) as e:
            raise HapeBlocked(f"no admissible prompt repair: {e}") from e
        mode = "patched"
    elif parent_version is not None:
        version, mode = parent_version, "reused"
    elif session.expand_route is not None:
        version, errors = None, []
        for attempt in range(1 + cfg.hape_max_prompt_revisions):   # each attempt is one priced Gateway call
            try:
                version = await expand_prompt(intent=session.intent, plan=plan, shot=shot, stage=stage, config=cfg,
                                              gateway=gateway, deadline=deadline, route=session.expand_route,
                                              run_id=session.run_id, run_scope=session.run_scope,
                                              anchor_sha256=anchor_sha256, attempt=attempt, endpoint=route.endpoint,
                                              delivery_cue=delivery_cue)
                break
            except ExpansionFailed as e:
                errors.append(str(e))
                if any(m in str(e) for m in NOT_REVISABLE):
                    break                                          # an admission problem; asking again cannot fix it
        if version is None:
            raise HapeBlocked(f"expansion failed after {len(errors)} attempt(s): " + " | ".join(errors)[:600])
        mode = "expanded"
    else:
        version = structure_prompt(intent=session.intent, plan=plan, shot=shot, stage=stage, config=cfg,
                                   run_id=session.run_id, endpoint=route.endpoint, delivery_cue=delivery_cue)
        mode = "structured"
    refs.append(history.save(version, workdir=store, deadline=deadline))
    if patch is not None:
        refs.append(history.save(patch, workdir=store, deadline=deadline))
    judge = session.staging_judge if alternative is not None else session.judge_route
    if judge is not None:
        scope = None
        if alternative is not None:
            scope = (f"Only this shot may appear. Preserve the opening composition and setting of "
                     f"{shot.description!r}; camera {shot.camera!r}; original action {shot.action!r}; "
                     f"original visible ending {shot.end_state!r}; duration {shot.duration_s:g}s. "
                     "Execution staging must introduce no other actions, future settings, composition changes "
                     "or new claims. An opening image shows only the initial instant. A motion prompt is one take.")
        verification = await verify_semantic(version, session.intent, plan=plan, shot=shot, gateway=gateway,
                                             deadline=deadline, llm_route=judge,
                                             run_scope=session.run_scope, shot_scope=scope)
    else:
        verification = verify_deterministic(version, session.intent, plan=plan, shot=shot)
    refs.append(history.save(verification, workdir=store, deadline=deadline))
    if verification.state != "PASS":
        open_ = [f"{v.atom_id}={v.verdict}" for v in verification.verdicts if v.verdict != "PRESERVED"]
        failed = [c.check_id for c in verification.checks if c.state == "FAIL"]
        if session.intent.coverage_state != "complete":
            failed.append("source intent extraction has uncovered clauses")
        raise HapeBlocked(f"{shot.shot_id}:{stage} intent verification {verification.state}: "
                          + ", ".join(open_ + failed)[:600])
    try:
        compiled = compile_prompt(version=version, verification=verification, plan=plan, shot=shot, stage=stage,
                                  profile=session.profile(route.endpoint, stage), anchor_sha256=anchor_sha256,
                                  generation_duration_s=_duration(route, stage))
    except (CompileBlocked, ValueError) as e:
        raise HapeBlocked(f"{shot.shot_id}:{stage} compile blocked: {e}") from e
    refs.append(history.save(compiled, workdir=store, deadline=deadline))
    return Prepared(version=version, verification=verification, compiled=compiled, mode=mode, patch=patch,
                    refs=tuple(refs))


def parent_version(parent_asset, *, workdir) -> PromptVersion:
    prov = getattr(parent_asset, "prompt_provenance", None) or {}
    h = prov.get("prompt")
    if not h:
        raise HapeBlocked(f"parent asset {parent_asset.asset_id} has no HAPE prompt lineage; HAPE repairs only "
                          "HAPE-produced stages")
    return history.load_version(h, workdir=Path(workdir).resolve() / HISTORY_DIR)
