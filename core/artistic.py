"""Artistic review, kept apart from mandatory correctness (contract 2.1).

Eight dimensions: brand_specificity, originality, narrative_clarity, visual_composition, emotional_impact,
editing_rhythm, typography, audiovisual_cohesion. Every observation says where it comes from:

  deterministic_heuristic  measured facts (cut times, shot lengths, on-screen reading speed). No score is
                           invented from them: score stays None, the measurements are the evidence.
  model_prediction         a VLM's rubric score through the gateway. It is a model's prediction of how a
                           viewer might respond, never a measured human response.
  human_review             scores from the blind before/after review (blind_packet / ingest_blind_review).

Artistic observations never change an evaluation verdict and never make an ineligible candidate eligible
(core.evaluation.compare_candidates ranks eligible candidates only).
"""
from __future__ import annotations

import csv
import json
import random
import shutil
from pathlib import Path

from .schemas import ARTISTIC_DIMENSIONS, ArtisticObservation, Plan

RUBRIC = {
    "brand_specificity": "Could this film only be for this brand/product? 1 = generic stock ad, 5 = unmistakably theirs.",
    "originality": "Is the idea/execution fresh? 1 = cliché AI-ad tropes, 5 = surprising and specific.",
    "narrative_clarity": "Is the story/message clear on one viewing? 1 = confusing, 5 = instantly clear.",
    "visual_composition": "Framing, staging, light, colour. 1 = sloppy, 5 = deliberate and striking.",
    "emotional_impact": "Did it make you feel something? 1 = nothing, 5 = strongly.",
    "editing_rhythm": "Do cuts and pacing serve the idea? 1 = arbitrary/jarring, 5 = musical and purposeful.",
    "typography": "Is on-screen text legible, well placed and on-brand? 1 = poor/garbled, 5 = excellent.",
    "audiovisual_cohesion": "Do sound and picture work together? 1 = disconnected, 5 = inseparable.",
}
READING_REFERENCE_CPS = 17.0     # common subtitle guideline, reported as a reference only (not a gate)
# Dimensions that depend on sound: frames cannot carry evidence for them (CORE-005).
AUDIO_DIMENSIONS = frozenset({"audiovisual_cohesion"})


def heuristic_observations(video: str | Path, plan: Plan, *, deadline=None) -> list[ArtisticObservation]:
    """Measured, scoreless observations for editing rhythm and typography."""
    out: list[ArtisticObservation] = []
    durations = [s.duration_s for s in plan.shots]
    if durations:
        ev = [f"planned shots: {len(durations)}, mean {sum(durations) / len(durations):.2f}s, "
              f"min {min(durations):.2f}s, max {max(durations):.2f}s"]
        try:
            from rendering.probe import ffprobe_json, summarize

            from .clip_checks import BANDS, PROXY_FPS, decode_proxy, measure_pairs
            info = summarize(ffprobe_json(Path(video), timeout=30))
            frames = decode_proxy(Path(video), info.width, info.height, timeout_s=60)
            cuts = [round(p["i"] / PROXY_FPS, 2) for p in measure_pairs(frames)
                    if not p.get("last") and p["mad"] > BANDS.cut_mad]
            ev.append(f"measured hard cuts at {cuts} s ({len(cuts)} cuts in {len(frames) / PROXY_FPS:.1f}s)")
        except Exception as e:                        # noqa: BLE001
            ev.append(f"cut measurement unavailable: {type(e).__name__}")
        out.append(ArtisticObservation(dimension="editing_rhythm", score=None, source="deterministic_heuristic",
                                       rationale="measurements only; rhythm quality needs a judge", evidence=ev))
    texts = []
    for s in plan.shots:
        for o in s.overlays or []:
            span = ((o.end_s if o.end_s is not None else s.duration_s) - (o.start_s or 0.0)) or s.duration_s
            texts.append((s.shot_id, o.text, span))
        if not s.overlays and s.on_screen_text.strip():
            texts.append((s.shot_id, s.on_screen_text, s.duration_s))
    if texts:
        ev = [f"{sid}: {len(t)} chars over {span:.1f}s = {len(t) / max(span, 0.1):.1f} chars/s "
              f"(reference {READING_REFERENCE_CPS:.0f} chars/s)" for sid, t, span in texts]
        out.append(ArtisticObservation(dimension="typography", score=None, source="deterministic_heuristic",
                                       rationale="reading speed per text card; legibility/design needs a judge",
                                       evidence=ev, shot_ids=[t[0] for t in texts]))
    out.append(audio_observation(video, plan, deadline=deadline))
    return out


def audio_observation(video: str | Path, plan: Plan, *, deadline=None) -> ArtisticObservation:
    """Audio-aware, scoreless evidence for audiovisual_cohesion (CORE-005): the declared audio intent and what
    the soundtrack measurably is (absent, near-silent, levels). Whether sound and picture WORK together needs a
    listener; the score stays None, so stills-only judgements never count as verified cohesion."""
    from .evaluation import audio_intent
    intent = audio_intent(plan)
    ev = [f"declared audio intent: {intent}"]
    try:
        from rendering.probe import ffprobe_json, summarize
        from rendering.tools import find_tool

        from .procs import run_bounded
        info = summarize(ffprobe_json(Path(video), timeout=30))
        if not info.has_audio:
            ev.append("no audio stream")
        else:
            r = run_bounded([find_tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(video), "-map", "0:a:0",
                             "-af", "volumedetect", "-f", "null", "-"], timeout_s=60, deadline=deadline,
                            operation="artistic.volumedetect")
            import re
            text = r.text(limit=20000)
            mean = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", text)
            peak = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", text)
            if r.ok and mean and peak:
                ev.append(f"audio stream: mean {mean.group(1)} dB, peak {peak.group(1)} dBFS"
                          + (" (near-silent)" if peak.group(1) == "-inf" or float(peak.group(1)) <= -50 else ""))
            else:
                ev.append("audio level measurement unavailable")
    except Exception as e:                            # noqa: BLE001
        ev.append(f"audio measurement unavailable: {type(e).__name__}")
    return ArtisticObservation(dimension="audiovisual_cohesion", score=None, source="deterministic_heuristic",
                               rationale="measured soundtrack facts only; cohesion needs a listener (full playback)",
                               evidence=ev)


def model_observations(frames: list[Path], plan: Plan, vlm, *, deadline=None) -> list[ArtisticObservation]:
    """Rubric scores predicted by a VLM (core.analyzers.GatewayVLM). Labelled model_prediction."""
    # Frames carry no sound: never ask a stills model about audio-dependent dimensions (CORE-005).
    statements = [(d, f"Rate {d} from 1 to 5. {RUBRIC[d]} Brand/concept: {plan.concept}")
                  for d in ARTISTIC_DIMENSIONS if d not in AUDIO_DIMENSIONS]
    prompt = ("Rate the advertisement from these frames. Reply JSON only: {\"scores\": [{\"dimension\": <name>, "
              "\"score\": 1..5 or null, \"rationale\": <one sentence>, \"confidence\": 0..1}]}.\n" +
              "\n".join(f"- {d}: {text}" for d, text in statements))
    from .vlm_contract import VLM_ENDPOINT, VLM_MODEL, vision_arguments, vision_output, require_transfer_preflight
    args = vision_arguments(prompt=prompt, image_urls=["PENDING_UPLOAD"] * len(frames))
    require_transfer_preflight(vlm.gw, cost_estimate_usd=vlm.cost, image_count=len(frames))
    args["image_urls"] = [vlm._upload(p) if deadline is None else vlm._upload(p, deadline=deadline) for p in frames]
    res = vlm.gw.call(VLM_ENDPOINT, args, operation="eval.artistic", endpoint_class="vlm",
                      timeout_s=vlm.timeout_s, cost_estimate_usd=vlm.cost, deadline=deadline,
                      requested_model=VLM_MODEL)
    if not res.ok:
        raise RuntimeError(f"artistic vlm {res.status}: {res.error}")
    import re
    raw = vision_output(res.output)
    m = re.search(r"\{.*\}", raw, re.S)
    data = json.loads(m.group(0)) if m else {}
    out = []
    for item in data.get("scores", []) if isinstance(data, dict) else []:
        d = item.get("dimension")
        if d not in ARTISTIC_DIMENSIONS or d in AUDIO_DIMENSIONS:   # unsupported by stills (CORE-005)
            continue
        sc = item.get("score")
        conf = item.get("confidence")
        out.append(ArtisticObservation(
            dimension=d, score=float(sc) if isinstance(sc, (int, float)) and 1 <= sc <= 5 else None,
            rationale=f"MODEL PREDICTION ({VLM_MODEL}), not a human response: {item.get('rationale', '')}",
            source="model_prediction",
            confidence=float(conf) if isinstance(conf, (int, float)) and 0 <= conf <= 1 else None))
    return out


# ── blind before/after review ──────────────────────────────────────────────────────────────────
def blind_packet(videos: dict[str, str | Path], out_dir: str | Path, *, seed: int | None = None) -> dict:
    """Write a blind review packet: anonymised copies (A, B, ...), the rubric, a response sheet, and the
    label key in a SEPARATE file that reviewers must not see. Returns {"packet": dir, "key": path}."""
    out = Path(out_dir)
    packet = out / "packet"
    packet.mkdir(parents=True, exist_ok=True)
    ids = list(videos)
    random.Random(seed).shuffle(ids)
    key = {}
    for i, cid in enumerate(ids):
        label = chr(ord("A") + i)
        src = Path(videos[cid])
        shutil.copyfile(src, packet / f"{label}{src.suffix}")
        key[label] = cid
    (packet / "RUBRIC.md").write_text(rubric_markdown(sorted(key)), encoding="utf-8")
    with open(packet / "responses.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["reviewer", "video", *ARTISTIC_DIMENSIONS, "preferred_overall", "notes"])
        for label in sorted(key):
            w.writerow(["", label, *([""] * len(ARTISTIC_DIMENSIONS)), "", ""])
    key_path = out / "KEY_DO_NOT_SHARE.json"
    key_path.write_text(json.dumps({"labels": key, "seed": seed}, indent=2), encoding="utf-8")
    return {"packet": str(packet), "key": str(key_path)}


def rubric_markdown(labels: list[str]) -> str:
    lines = ["# Blind review", "",
             f"Watch every video ({', '.join(labels)}) in the given order, twice, with sound. You do not know "
             "which is the earlier or later version; do not try to find out.", "",
             "Score each dimension 1-5 (whole numbers; leave blank if you cannot judge). Then name the video you "
             "prefer overall. Score independently: do not discuss with other reviewers before submitting.", "",
             "| Dimension | Question |", "|---|---|"]
    lines += [f"| {d} | {q} |" for d, q in RUBRIC.items()]
    lines += ["", "Fill in `responses.csv` (one row per video).", ""]
    return "\n".join(lines)


def ingest_blind_review(responses_csv: str | Path, key_json: str | Path) -> dict[str, list[ArtisticObservation]]:
    """Map blind scores back to candidates: mean per dimension over INDEPENDENT reviewers, source=human_review.

    One rating per (reviewer, video, dimension) (CORE-006): a reviewer who submits the same video twice is
    counted once (their latest non-blank score wins), reviewer names are compared case- and
    whitespace-insensitively, and rows without a reviewer are not counted at all, since they cannot be shown
    to come from an independent person. Dropped rows are reported in each observation's evidence."""
    key = json.loads(Path(key_json).read_text(encoding="utf-8"))["labels"]
    latest: dict[tuple[str, str, str], float] = {}          # (candidate, reviewer, dimension) -> score
    duplicates: dict[str, int] = {}
    anonymous: dict[str, int] = {}
    with open(responses_csv, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cid = key.get((row.get("video") or "").strip())
            if not cid:
                continue
            reviewer = " ".join((row.get("reviewer") or "").split()).casefold()
            if not reviewer:
                anonymous[cid] = anonymous.get(cid, 0) + 1
                continue
            for d in ARTISTIC_DIMENSIONS:
                v = (row.get(d) or "").strip()
                if v.replace(".", "", 1).isdigit() and 1 <= float(v) <= 5:
                    k = (cid, reviewer, d)
                    if k in latest:
                        duplicates[cid] = duplicates.get(cid, 0) + 1
                    latest[k] = float(v)
    acc: dict[str, dict[str, list[float]]] = {}
    reviewers: dict[str, set] = {}
    for (cid, reviewer, d), v in latest.items():
        acc.setdefault(cid, {}).setdefault(d, []).append(v)
        reviewers.setdefault(cid, set()).add(reviewer)
    out: dict[str, list[ArtisticObservation]] = {}
    for cid, dims in acc.items():
        n = len(reviewers[cid])
        dropped = [f"duplicate_ratings_replaced={duplicates[cid]}"] if duplicates.get(cid) else []
        dropped += [f"unattributed_rows_ignored={anonymous[cid]}"] if anonymous.get(cid) else []
        out[cid] = [ArtisticObservation(dimension=d, score=round(sum(v) / len(v), 2), source="human_review",
                                        rationale=f"mean of {len(v)} blind ratings ({n} reviewers)",
                                        evidence=[f"ratings={v}", *dropped]) for d, v in dims.items()]
    return out
