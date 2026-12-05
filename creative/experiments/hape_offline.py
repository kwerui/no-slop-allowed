"""Offline HAPE harness (H4-H6): explicitly fake provider and evaluator, real local media bytes, real renderer.

Nothing here is a model generation or a quality measurement:
- `FakeMediaTransport` is `paid=False`; it never opens a network connection. Each "generation" writes a fresh
  local PNG (Pillow) or a 5 s H.264 clip (ffmpeg lavfi) whose bytes differ per request, so hashes, caching,
  lineage and preservation are exercised on real files. LLM endpoints return queued JSON fixtures.
- `FixtureEvaluator` returns scripted EvaluationReports bound to the actual bytes, evaluator version
  `FIXTURE_EVAL/1`. Its verdicts are fixture states chosen by the test, never evidence of creative quality.
- The final cut uses the existing `rendering.render_storyboard` with ffmpeg on those files.
"""
from __future__ import annotations

import itertools
import json
import subprocess
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

FAKE_LABEL = "FAKE_PROVIDER_FIXTURE: deterministic local media, not a model generation"
EVAL_VERSION = "FIXTURE_EVAL/1"
LLM_ENDPOINTS = ("fake/llm-expand", "fake/llm-judge")
_MEDIA = itertools.count(1)          # process-wide: every fake "generation" has distinct bytes


def reset_media_counter() -> None:
    """Restart the fixture byte sequence (benchmark reproducibility); never needed in production."""
    global _MEDIA
    _MEDIA = itertools.count(1)


def make_png(path: Path, n: int, size=(160, 90)) -> Path:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", size, ((40 + 37 * n) % 256, (90 + 53 * n) % 256, (150 + 71 * n) % 256))
    ImageDraw.Draw(img).ellipse((size[0] // 3, size[1] // 4, 2 * size[0] // 3, 3 * size[1] // 4),
                                fill=(200, 30 + n % 50, 40))
    img.save(path)
    return path


def make_clip(path: Path, n: int, *, seconds: float = 5, static_until: float | None = None) -> Path:
    """Real H.264 clip. `static_until` holds a still frame first, then moves (for complete-action trims)."""
    src = f"testsrc2=size=160x90:rate=24:duration={seconds}"
    vf = f"hue=h={(n * 47) % 360}"
    if static_until:
        vf = f"hue=h={(n * 47) % 360},tpad=start_duration={static_until}:start_mode=clone"
        src = f"testsrc2=size=160x90:rate=24:duration={seconds - static_until}"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", src, "-vf", vf, "-pix_fmt", "yuv420p",
                    "-c:v", "libx264", "-preset", "ultrafast", "-r", "24", str(path)], check=True, timeout=60)
    return path


class FakeMediaTransport:
    """paid=False fixture transport. Records every submission; returns local file locations only."""
    paid = False
    supports_cancel = True
    label = FAKE_LABEL

    def __init__(self, root: Path, llm_outputs: list | None = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.calls: list[tuple[str, dict]] = []
        self.llm_outputs = list(llm_outputs or [])

    async def submit(self, endpoint, arguments):
        self.calls.append((endpoint, json.loads(json.dumps(arguments))))
        return f"fake-{len(self.calls)}"

    async def result(self, endpoint, request_id):
        from core.providers import TransportResult
        if endpoint in LLM_ENDPOINTS:
            if not self.llm_outputs:
                raise ValueError("FAKE LLM: no fixture output queued")
            return TransportResult({"output": self.llm_outputs.pop(0)}, actual_model="fake/llm-fixture")
        n = next(_MEDIA)
        if "video" in endpoint:
            out = {"video": {"url": str(make_clip(self.root / f"clip-{n}.mp4", n))}}
        else:
            out = {"images": [{"url": str(make_png(self.root / f"key-{n}.png", n))}]}
        return TransportResult(out, actual_model="fake:" + endpoint)

    async def cancel(self, endpoint, request_id):
        return True

    def generation_calls(self) -> list[str]:
        return [e for e, _ in self.calls if e not in LLM_ENDPOINTS]


@dataclass
class FixtureEvaluator:
    """Scripted stage evaluator bound to actual bytes. `script[(shot, stage)]` lists per-attempt overrides
    {check_id: state}; missing entries PASS. Version FIXTURE_EVAL/1; never a quality claim."""
    script: dict = field(default_factory=dict)
    seen: dict = field(default_factory=dict)
    version: str = EVAL_VERSION

    async def __call__(self, *, asset, shot, plan, **kw):
        from core.evaluation import asset_required_checks, plan_hash
        from core.schemas import CheckResult, EvaluationReport, UsableInterval
        key = (shot.shot_id, asset.stage)
        i = self.seen.setdefault(key, {}).setdefault(asset.sha256, len(self.seen[key]))
        overrides = (self.script.get(key) or [{}])[min(i, len(self.script.get(key) or [{}]) - 1)]
        families = [("technical:decode", "technical"), ("identity@" + shot.shot_id, "identity"),
                    ("action:" + shot.shot_id, "action"), ("camera:" + shot.shot_id, "camera")]
        if asset.stage != "motion":       # the real keyframe evaluator always asks these Vision questions
            families += [("composition:subject_visible@" + shot.shot_id, "composition"),
                         ("artifact:severe@" + shot.shot_id, "artifact")]
        from core.requirements import keyframe_art_direction, subject_ending
        if asset.stage == "motion" and subject_ending(shot):
            families.append(("end_state:" + shot.shot_id, "action"))
        if asset.stage != "motion" and keyframe_art_direction(plan, shot):
            families.append(("composition:art_direction@" + shot.shot_id, "composition"))
        existing = {cid for cid, _ in families}
        # temporal event stage checks (event:<stage>@shot) belong to the action family, as in core.temporal_events
        families.extend((cid, "action" if cid.startswith("event:") else cid.split(':')[0].split('@')[0])
                        for cid in asset_required_checks(plan, shot, asset.stage) if cid not in existing)
        checks = []
        for cid, fam in families:
            state = overrides.get(cid, "PASS")
            checks.append(CheckResult(check_id=cid, family=fam, mandatory=True, state=state, shot_ids=[shot.shot_id],
                                      confidence=1, evidence=["FIXTURE: scripted state, not a measurement"],
                                      method="FIXTURE", reason="" if state in ("PASS", "FAIL") else "FIXTURE: unmeasured",
                                      observed=({"keyframe_sha256":asset.source_hashes[0]} if cid.startswith('provenance:keyframe@')
                                                else {"action_range_s": [1, 2]} if fam in ("action", "camera") else {})))
        return EvaluationReport(kind="clip" if asset.stage == "motion" else "keyframe", subject_uri=asset.uri,
                                subject_sha256=asset.sha256, plan_id=plan.plan_id, plan_hash=plan_hash(plan),
                                shot_ids=[shot.shot_id],
                                reference_hashes={r.reference_id: r.sha256 for r in plan.references
                                                  if r.reference_id in shot.reference_ids},
                                checks=checks, usable_intervals=[UsableInterval(
                                    start_s=0, end_s=5, action_state="PASS", confidence=1,
                                    action_evidence="FIXTURE localized action range [1,2] s")],
                                evaluator_version=self.version)


def cut_report(candidate, plan, *, states: dict, injected: str = ""):
    """Scripted cut-level report bound to the candidate's bytes. FAIL checks carry Core suggestions, exactly as
    core.evaluation emits them; `injected` puts hostile text in evaluator-controlled fields (HAPE-027)."""
    from core.evaluation import plan_hash
    from core.schemas import CheckResult, CorrectionSuggestion, EvaluationReport, RepairTarget
    op = {"action": ("regenerate_motion", "motion"), "camera": ("regenerate_motion", "motion"),
          "identity": ("regenerate_keyframe", "keyframe"), "composition": ("regenerate_keyframe", "keyframe"),
          "text": ("rerender_overlay", "overlay")}
    checks = [CheckResult(check_id="technical:decode", family="technical", mandatory=True, state="PASS",
                          evidence=["FIXTURE"], method="FIXTURE")]
    for cid, state in states.items():
        fam = cid.split(":")[0].split("@")[0]
        shot = cid.split(":")[-1].split("@")[-1]
        operation, stage = op[fam]
        checks.append(CheckResult(
            check_id=cid, family=fam, mandatory=True, state=state, shot_ids=[shot], method="FIXTURE",
            evidence=["FIXTURE: scripted state, not a measurement"], reason=injected if state != "PASS" else "",
            defects=[injected] if injected and state == "FAIL" else [],
            suggestion=CorrectionSuggestion(operation=operation, instructions=injected,
                                            target=RepairTarget(shot_ids=[shot], stage=stage, instructions=injected))
            if state == "FAIL" else None))
    # The complete mandatory inventory: entries the scenario does not script are FIXTURE PASS (never measured).
    from core.evaluation import advertisement_inventory
    inventory = advertisement_inventory(plan)
    scripted = {c.check_id for c in checks}
    for need in inventory:
        if not any(a in scripted for a in need.split("|")):
            cid = need.split("|")[0]
            prefix = cid.split(":")[0].split("@")[0]
            fam = {"motion": "action", "delivered_end_state": "action"}.get(prefix, prefix)
            checks.append(CheckResult(check_id=cid, family=fam, mandatory=True,
                                      state="PASS", method="FIXTURE",
                                      evidence=["FIXTURE: scripted state, not a measurement"]))
    return EvaluationReport(kind="advertisement", subject_uri=candidate.asset_uri, subject_sha256=candidate.sha256,
                            plan_id=plan.plan_id, plan_hash=plan_hash(plan), candidate_id=candidate.candidate_id,
                            shot_ids=[s.shot_id for s in plan.shots], checks=checks, evaluator_version=EVAL_VERSION,
                            expected_checks=inventory)


def fixture(root: Path):
    """Brief, approved reference, planner-produced production plan (fallback concept, one generated video shot +
    deterministic cards), real production routes. Returns a dict for tests/CLI."""
    from agent.planner import fallback_concept
    from core.schemas import Brief
    from creative.media import digest
    from creative.planning import ground_brief, select_concept, to_plan
    from creative.routes import motion_comparison_routes, reference_keyframe_route
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    image = make_png(root / "reference.png", 0)
    brief = Brief(brief_id="b", path="fixture", title="Flower",
                  text="# Flower\nPromote this red flower film.\nDelivery: 12 seconds, 16:9.")
    ref = {"id": "ref-flower", "path": str(image), "sha256": digest(image), "kind": "product",
           "provenance": "AUTHORED FIXTURE", "approval": "approved", "allowed_uses": ["production"]}
    direction = ground_brief(brief, references=[ref])
    caps = {"mock": {"state": "VERIFIED", "evidence_ref": "fixture-only",
                     "modalities": ["generative_motion", "source_footage", "deterministic_graphics"],
                     "actions": ["petals sway", "fade_in"], "camera_moves": ["hold"]}}
    concept = deepcopy(fallback_concept(direction))
    concept["shots"][0].update(modality="generative_motion", reference_ids=["ref-flower"], requires_exact_identity=True,
                               capability_id="mock", subject_actions=["petals sway"], permitted_fallback="fail")
    chosen, selected = select_concept([concept], direction, capabilities=caps)
    plan = to_plan(brief, chosen, direction, selected, 4, capabilities=caps)
    routes = {"keyframe": reference_keyframe_route(plan.aspect_ratio),
              "motion": motion_comparison_routes()["kling-2.5-turbo"]}
    return {"brief": brief, "plan": plan, "routes": routes, "reference": ref, "capabilities": caps}
