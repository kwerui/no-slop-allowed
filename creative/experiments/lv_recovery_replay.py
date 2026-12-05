"""Offline replay of the failed Louis Vuitton production through the real production path (BUG-01..04).

Nothing leaves this machine: the gateway is paid=False and every provider answer is a local file. The replay reads
the saved run workspace without changing it and writes everything to a separate output directory.

What is real here: the validated plan, the saved FLUX keyframes and the one saved Veo clip, the saved Florence-2 OCR
outputs and saved Haiku image verdicts for those exact bytes, the production executor, HAPE (structured, local), the
keyframe/clip evaluators' deterministic measurements (decode, aspect, optical-flow camera and subject motion) and
the renderer. What is controlled (and labelled in the manifest): the text-corroboration answers (taken from an
operator's visual inspection of the saved images), perception answers for bytes that were never evaluated, and
provider answers for requests the failed run never reached (substitute images; clips derived from the one real Veo
clip with a synthetic camera move). Controlled answers prove recovery mechanics, never creative quality.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

LV = Path("K:/unflat-production/louis-vuitton-live/run/louis-vuitton")
SAVED = LV / "work/run_57e000270a83/creative-933898a6df1188a03608"
REFS = Path("K:/unflat-production/north-pier-live/assets")
A1_FIRST, A1_CHILD = "8e07dbbf3f70e35f73909f743a769f4e4db8786e2e337f26f3c95c4a4867614e.png", \
    "6403a3807ad217fd3cd496623ef1f38f499023a36913f1ae8ba5ea3077b04674.png"
A2_KEY = "8bba6ed80aa6bfd719786540ab858e786a73bd7179004a186cf3cc1892cdc611.png"
A3_FIRST, A3_CHILD = "1a233766fe9a962f73169eb710e284ce6fb26fc5edc478fefb12bbfce36d9b04.png", \
    "abe94a97ec3215263de9c53ed14f6fb9f7b7a08a8adf6e74ff2e11d1b7b02545.png"
A2_CLIP = "e08f404ceb4aa0ac00a601f8752fbbde264f46da96122f56180daa28ad20f12e.mp4"
# Operator inspection of the saved full-resolution images (controlled answer; True = no writing visible).
CORROBORATION = {A1_FIRST: (False, "steel ruler with printed numerals 21 23 37 67 00 11 left of the panel"),
                 A1_CHILD: (True, "hands, needle, thread, brass button, awl, scissors, paper; no writing"),
                 A3_FIRST: (True, "trunk, brass clasps, rivets, tools; no writing"),
                 A3_CHILD: (True, "trunk, brass clasps, rivets, leather goods; no writing")}


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *map(str, args)], check=True)


def moved_clip(src: Path, out: Path, move: str) -> Path:
    """Controlled provider answer: the real Veo clip with a synthetic camera move (crop window travel)."""
    vf = {"tilt_down": "crop=iw*0.8:ih*0.8:(iw-iw*0.8)/2:(ih-ih*0.8)*t/4",
          "push_in": "scale=w='trunc(1920*(1+0.3*t/4)/2)*2':h=-2:eval=frame,crop=1920:1080"}[move]
    ffmpeg("-i", src, "-vf", vf + ",scale=1920:1080,setsar=1", "-an", "-c:v", "libx264", "-crf", "18",
           "-pix_fmt", "yuv420p", "-r", "24", out)
    return out


def short_action_clip(src: Path, out: Path) -> Path:
    """Controlled answer for the 3 s a4 shot: 2.4 s of the real Veo motion with a synthetic tilt-up, then the last
    frame held under a slow light change (not frozen, no motion), so the action and camera move complete inside the shot."""
    ffmpeg("-i", src, "-filter_complex",
           "[0:v]trim=0:2.4,setpts=PTS-STARTPTS,crop=iw*0.8:ih*0.8:(iw-iw*0.8)/2:(ih-ih*0.8)*(1-min(t/2.4\,1)),"
           "scale=1920:1080,setsar=1,fps=24[a];[a]split[a1][a2];[a2]trim=start_frame=56:end_frame=57,"
           "setpts=PTS-STARTPTS,loop=loop=37:size=1:start=0,setpts=N/24/TB,eq=brightness=0.08*t:eval=frame[b];"
           "[a1][b]concat=n=2:v=1[o]", "-map", "[o]", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
           "-r", "24", out)
    return out


def saved_verdicts() -> tuple[dict, dict]:
    """sha -> {check_id: state} for saved VLM checks and sha -> saved OCR text, from the run's own reports."""
    vlm, ocr = {}, {}
    reports = [json.loads(p.read_text(encoding="utf-8")) for p in SAVED.glob("rejected-*.json")]
    cache = json.loads((SAVED / "production.json").read_text(encoding="utf-8"))["assets"]
    for asset, ev in [(r["asset"], r["evaluation"]) for r in reports] + [(a, a["evaluation"]) for a in cache]:
        for c in ev["checks"]:
            if str(c.get("method") or "").startswith("vlm:"):
                vlm.setdefault(asset["sha256"], {})[c["check_id"].split("@")[0]] = c["state"]
            if c["check_id"].startswith("text:unintended@"):
                o = c.get("observed") or {}
                ocr[asset["sha256"]] = (o.get("unintended") or o.get("reads") or [""])[0]
    return vlm, ocr


class Transport:
    """paid=False provider: answers each request from a per-shot queue of local files, and records it."""
    paid = False
    supports_cancel = True
    label = "LV-OFFLINE-REPLAY"

    def __init__(self, plan, queues: dict, out: Path):
        self.plan, self.queues, self.out = plan, {k: list(v) for k, v in queues.items()}, out
        self.calls, self.served = [], {}
        self.key_shot = {}

    def _shot(self, endpoint, args):
        if "image-to-video" in endpoint:
            data = base64.b64decode(args["image_url"].split(",", 1)[1])
            return self.key_shot[hashlib.sha256(data).hexdigest()], "motion"
        hits = [s.shot_id for s in self.plan.shots if s.description[:60] in args.get("prompt", "")]
        if len(hits) != 1:
            raise ValueError("cannot attribute keyframe request to exactly one shot")
        return hits[0], "keyframe"

    async def submit(self, endpoint, arguments):
        shot, stage = self._shot(endpoint, arguments)
        queue = self.queues.get((shot, stage)) or []
        if not queue:
            raise ValueError(f"no saved or controlled answer for {shot}:{stage}")
        path, label = queue.pop(0)
        rid = f"replay-{len(self.calls) + 1}"
        self.calls.append({"request_id": rid, "shot_id": shot, "stage": stage, "endpoint": endpoint,
                           "served": str(path), "served_sha256": sha(path), "label": label,
                           "prompt_sha256": hashlib.sha256(arguments.get("prompt", "").encode()).hexdigest()})
        if stage == "keyframe":
            self.key_shot[sha(path)] = shot
        self.served[rid] = path
        return rid

    async def result(self, endpoint, request_id):
        from core.providers import TransportResult
        p = self.served[request_id]
        return TransportResult({"video": {"url": str(p)}} if "video" in endpoint else {"images": [{"url": str(p)}]},
                               actual_model="replay:" + endpoint)

    async def cancel(self, endpoint, request_id):
        return True


def analyzers(vlm, ocr, log):
    from core.evaluation import Analyzers, Judgement, TextRead

    def ocr_fn(path, deadline=None):
        text = ocr.get(sha(path), "")
        log.append({"analyzer": "ocr", "sha256": sha(path), "text": text,
                    "label": "saved Florence-2 output" if sha(path) in ocr else "controlled: no text"})
        return [TextRead(text=text)] if text.strip(".").strip() else []

    def inspect_image(path, questions, deadline=None):
        h, name = sha(path), Path(path).name
        saved = vlm.get(h, {})
        out = {}
        for q in questions:
            if q.question_id.endswith("#corroboration"):
                key = next((k for k in CORROBORATION if sha(SAVED / k) == h), None)
                holds, ev = CORROBORATION[key] if key else (True, "controlled: no writing in substitute image")
                out[q.question_id] = Judgement("PASS" if holds else "FAIL", 0.9, (ev,),
                                               defects=() if holds else (ev,), method="controlled:operator-inspection")
                log.append({"analyzer": "corroboration", "sha256": h, "holds": holds, "evidence": ev})
                continue
            state = saved.get(q.question_id.split("@")[0])
            out[q.question_id] = Judgement(state or "PASS", 0.9, ("saved Haiku verdict" if state else
                                                                  "controlled: never evaluated in the run",),
                                           defects=("saved FAIL verdict",) if state == "FAIL" else (),
                                           method="replay:saved-vlm" if state else "controlled")
        return out

    def inspect_frames(frames, questions, deadline=None):
        return {q.question_id: Judgement("PASS", 0.9, ("controlled perception",), method="controlled",
                                         observed={"subject_motion": True}) for q in questions}
    return Analyzers(ocr=ocr_fn, inspect_image=inspect_image, inspect_frames=inspect_frames)


async def produce(plan, brief, routes, work, transport, evaluate_asset, hape, an):
    from core.deadline import Deadline
    from core.providers import ProviderGateway, SpendingPolicy
    from creative.production import render
    gateway = ProviderGateway(transport, spending=SpendingPolicy(uploads_authorized=True))
    cand = await render(plan=plan, brief=brief, workdir=work, deadline=Deadline.after(3600), gateway=gateway,
                        routes=routes, provider_authorized=True, allow_reference_upload=True,
                        evaluate_asset=evaluate_asset, analyzers=an, local_result_roots=(LV.parent, REFS, work.parent),
                        hape=hape, max_parallel_shots=3)
    return cand, gateway


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="K:/unflat-production/louis-vuitton-recovery-replay")
    a = ap.parse_args(argv)
    out = Path(a.out) / time.strftime("%Y%m%dT%H%M%S")
    controlled = out / "controlled"
    controlled.mkdir(parents=True)
    before = {p.name: sha(p) for p in SAVED.iterdir() if p.is_file()}
    from creative.experiments import production_config
    built = production_config.build(REFS, out / "config")          # prices bound to the current evaluator
    os.environ["SLON_CREATIVE_CONFIG"] = built["config"]
    from core.config import ExecutionConfig
    from core.deadline import Deadline
    from core.evaluation import EVALUATOR_VERSION
    from core.schemas import Brief, Plan
    from creative.evaluation_adapter import asset_evaluator
    from creative.prompt_engine.session import HapeSession
    from creative.route_selection import select, validate_paid_routes
    plan = Plan.model_validate(json.loads((LV / "plan-checkpoint.json").read_text(encoding="utf-8"))["plan"])
    brief_path = Path(json.loads((LV / "traces.json").read_text(encoding="utf-8"))["brief"])
    from agent.planner import read_brief
    brief = read_brief(brief_path)                             # the CLI's own brief loader
    if brief.brief_id != plan.brief_id:
        raise ValueError("saved plan does not belong to this brief")
    routes = select(plan, Deadline.after(9000))
    generated = [s for s in plan.shots if s.modality in {"generated_video", "generated_still"}]
    quote = validate_paid_routes(plan, routes, generated, Deadline.after(9000),
                                 repair_shots={s.shot_id for s in generated})
    real_clip = SAVED / A2_CLIP
    clips = {m: moved_clip(real_clip, controlled / f"{m}.mp4", m) for m in ("tilt_down", "push_in")}
    trunk, leather = controlled / "a3-substitute.png", controlled / "a4-substitute.png"
    for src, dst in ((REFS / "refs/lv-trunk.png", trunk), (REFS / "refs/lv-leather.png", leather)):
        ffmpeg("-i", src, "-vf", "crop=iw:trunc(iw*9/16/2)*2,scale=2736:1536", "-frames:v", "1", dst)   # 16:9
    real, ctrl = "saved provider response (real)", "controlled substitute"
    queues = {("a1", "keyframe"): [(SAVED / A1_FIRST, real), (SAVED / A1_CHILD, real)],
              ("a2", "keyframe"): [(SAVED / A2_KEY, real)],
              ("a3", "keyframe"): [(SAVED / A3_FIRST, real), (SAVED / A3_CHILD, real), (trunk, ctrl)],
              ("a4", "keyframe"): [(leather, ctrl)],
              ("a1", "motion"): [(clips["push_in"], ctrl + ": real Veo a2 clip + synthetic push-in")],
              ("a2", "motion"): [(real_clip, real), (clips["tilt_down"], ctrl + ": real Veo a2 clip + synthetic tilt")],
              ("a3", "motion"): [(clips["push_in"], ctrl + ": real Veo a2 clip + synthetic push-in")],
              ("a4", "motion"): [(short_action_clip(real_clip, controlled / "a4-motion.mp4"),
                                  ctrl + ": 2.4 s of the real Veo a2 clip + synthetic tilt-up, then a held frame")]}
    vlm, ocr = saved_verdicts()
    log = []
    an = analyzers(vlm, ocr, log)
    evaluate_asset = asset_evaluator(an)
    work = out / "work"
    hape = HapeSession.open(config=ExecutionConfig(hape_enabled=True), brief=brief, plan=plan, run_id="lv-replay")
    t1 = Transport(plan, queues, out)
    result = {"evaluator_version": EVALUATOR_VERSION, "evaluator_fingerprint": built["evaluator_fingerprint"],
              "plan_id": plan.plan_id}
    try:
        cand, gw = asyncio.run(produce(plan, brief, routes, work, t1, evaluate_asset, hape, an))
        result["first_run"] = {"state": "CANDIDATE", "candidate_id": cand.candidate_id, "uri": cand.asset_uri,
                               "sha256": sha(cand.asset_uri),
                               "assets": [{"shot_id": x.shot_id, "stage": x.stage, "sha256": x.sha256}
                                          for x in cand.assets]}
    except Exception as exc:                                   # noqa: BLE001 - recorded, then reported
        result["first_run"] = {"state": "FAILED", "error": f"{type(exc).__name__}: {exc}"[:600]}
    result["provider_requests"] = t1.calls
    result["analyzer_log"] = log
    result["recovery_receipts"] = {p.name: json.loads(p.read_text(encoding="utf-8"))
                                   for p in work.rglob("asset-recovery-*.json")}
    quoted = {}
    for item in quote["request_items"]:
        if item["kind"] == "generation":
            quoted[item["route"]] = quoted.get(item["route"], 0) + item["count"]
    used = {}
    for c in t1.calls:
        used[c["endpoint"]] = used.get(c["endpoint"], 0) + 1
    result["admission"] = {"usd_bound": quote["exposure"]["usd_bound"],
                           "requests_bound": quote["exposure"]["requests_bound"],
                           "quoted_generations": quoted, "used_generations": used,
                           "within_quote": all(used[k] <= quoted.get(k, 0) for k in used)}
    if result["first_run"]["state"] == "CANDIDATE":
        # Restart in the same workspace. The provider may only replay answers the first run already received, in
        # the same order (what the paid journal serves at $0 by logical request id); it refuses anything new.
        answered = {}
        for c in t1.calls:
            answered.setdefault((c["shot_id"], c["stage"]), []).append((Path(c["served"]), "journal replay"))
        t2 = Transport(plan, answered, out)
        t2.key_shot = dict(t1.key_shot)          # accepted keyframes now come from the cache, not the provider
        hape2 = HapeSession.open(config=ExecutionConfig(hape_enabled=True), brief=brief, plan=plan,
                                 run_id="lv-replay")
        try:
            again, _ = asyncio.run(produce(plan, brief, routes, work, t2, evaluate_asset, hape2, an))
            same = sorted((x.shot_id or "", x.stage, x.sha256) for x in again.assets) == sorted(
                (x["shot_id"] or "", x["stage"], x["sha256"]) for x in result["first_run"]["assets"])
            result["restart"] = {"state": "CANDIDATE", "journal_replays": len(t2.calls), "new_requests": 0,
                                 "replayed": [(c["shot_id"], c["stage"], c["served_sha256"][:16]) for c in t2.calls],
                                 "asset_hashes_equal": same,
                                 "final_cut_sha256": sha(again.asset_uri), "same_final_cut": sha(again.asset_uri) ==
                                 result["first_run"]["sha256"]}
        except Exception as exc:                               # noqa: BLE001
            result["restart"] = {"state": "FAILED", "error": f"{type(exc).__name__}: {exc}"[:600],
                                 "journal_replays": len(t2.calls),
                                 "replayed": [(c["shot_id"], c["stage"], c["served_sha256"][:16]) for c in t2.calls]}
    after = {p.name: sha(p) for p in SAVED.iterdir() if p.is_file()}
    result["original_workspace_unchanged"] = before == after
    (out / "replay-result.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("first_run", "admission", "original_workspace_unchanged")}
                     | {"restart": result.get("restart"), "out": str(out)}, indent=1, default=str)[:4000])
    return 0 if result["first_run"]["state"] == "CANDIDATE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
