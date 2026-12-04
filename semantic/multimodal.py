"""Minimal frame-sampled VLM evaluator; scores are accepted only with its frame evidence."""

from __future__ import annotations

import bisect

import json
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from core.schemas import Brief, Candidate, Plan, ToolCall

from core.vlm_contract import (VLM_ENDPOINT, VLM_MODEL, vision_arguments, vision_output,
                               require_transfer_preflight)


class FalClient(Protocol):
    def upload_file(self, path: str) -> str: ...
    def subscribe(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


def _contact_sheet(path: Path, destination: Path, samples: int = 6) -> list[int]:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"cannot decode candidate video: {path}")
    count = max(1, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
    indexes = sorted({round(index * (count - 1) / max(1, samples - 1)) for index in range(samples)})
    frames = []
    for index in indexes:
        capture.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = capture.read()
        if ok:
            frames.append(frame)
    capture.release()
    if not frames:
        raise ValueError("candidate video has no sampled frames")
    height = min(frame.shape[0] for frame in frames)
    frames = [cv2.resize(frame, (round(frame.shape[1] * height / frame.shape[0]), height)) for frame in frames]
    sheet = cv2.hconcat(frames)
    if not cv2.imwrite(str(destination), sheet):
        raise RuntimeError("failed to write VLM contact sheet")
    return indexes[:len(frames)]


SPIKE_FACTOR = 3.0          # a frame change > 3x the median change is suspicious (heuristic, uncalibrated)
SPIKE_MIN_MAD = 4.0         # ... and at least this mean-abs luma difference at 64 px
MAX_SPIKES = 3              # bursts added to the sheet (3 frames each)
COVERAGE_GAP_S = 1.0        # a stretch longer than this with no sampled frame is reported as unsampled
DETAIL_LONG_SIDE = 1024     # detail frames for small logos/products (SEM-018)
MAX_DETAILS = 6


def _frame_scan(path: Path) -> tuple[list[int], list[float]]:
    """One sequential 64-px luma pass: (abrupt-change frame indexes (SEM-017), every frame's own timestamp in
    seconds from the first frame). Real timestamps, not index/fps: a variable-frame-rate clip keeps true times (G2)."""
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return [], []
    mads, times, prev, first = [], [], None, None
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            t = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            first = t if first is None else first
            times.append(t - first)
            g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA)
            g = g.astype(np.int16)
            mads.append(float(np.abs(g - prev).mean()) if prev is not None else 0.0)
            prev = g
    finally:
        capture.release()
    if len(mads) < 3:
        return [], times
    med = float(np.median(mads[1:]))
    cand = [i for i in range(1, len(mads)) if mads[i] > max(SPIKE_MIN_MAD, SPIKE_FACTOR * med)]
    return sorted(sorted(cand, key=lambda i: -mads[i])[:MAX_SPIKES]), times


def _change_spikes(path: Path) -> list[int]:
    """Frame indexes where the picture changes abruptly (SEM-017), from one sequential 64-px luma pass."""
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return []
    mads, prev = [], None
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA)
            g = g.astype(np.int16)
            mads.append(float(np.abs(g - prev).mean()) if prev is not None else 0.0)
            prev = g
    finally:
        capture.release()
    if len(mads) < 3:
        return []
    med = float(np.median(mads[1:]))
    # a short artefact is a spike in AND a spike out; a cut is a single step - both are worth a look
    cand = [i for i in range(1, len(mads)) if mads[i] > max(SPIKE_MIN_MAD, SPIKE_FACTOR * med)]
    return sorted(sorted(cand, key=lambda i: -mads[i])[:MAX_SPIKES])


def _coverage(samples: list[dict[str, Any]], media_duration: float) -> dict[str, Any]:
    ts = sorted({s["timestamp_seconds"] for s in samples if s.get("timestamp_seconds") is not None})
    edges = [0.0, *ts, media_duration]
    gaps = [(a, b) for a, b in zip(edges, edges[1:]) if b - a > COVERAGE_GAP_S]
    return {"max_gap_s": round(max((b - a for a, b in zip(edges, edges[1:])), default=media_duration), 3),
            "unsampled_intervals_s": [[round(a, 3), round(b, 3)] for a, b in gaps],
            "complete": not gaps}


def _shot_aware_contact_sheet(path: Path, destination: Path, plan: Plan,
                              spans: list[dict] | None = None) -> list[dict[str, Any]]:
    """Build one compact, labelled sheet with early/mid/late evidence for each shot. Shot boundaries come from
    the RENDERED timeline when given (SEM-019); otherwise planned durations scaled to the media length are used
    and every sample is labelled `localization: approximate`."""
    from core.rendered import approximate_spans
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"cannot decode candidate video: {path}")
    count = max(1, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
    fps = capture.get(cv2.CAP_PROP_FPS) or 1.0
    spikes, times = _frame_scan(path)
    if times:                                   # G2: true per-frame times (variable frame rate stays exact)
        count = len(times)
    else:
        times = [i / fps for i in range(count)]
    media_duration = max(0.0, times[-1])

    def index_at(t: float) -> int:
        k = bisect.bisect_left(times, t)
        if k >= count:
            return count - 1
        return k if k == 0 or times[k] - t <= t - times[k - 1] else k - 1
    exact = bool(spans)
    spans = spans or approximate_spans(plan, media_duration)
    samples: list[dict[str, Any]] = []
    for span in spans:
        start, end = span["start_s"], span["end_s"]
        for phase, fraction in (("early", 0.2), ("mid", 0.5), ("late", 0.8)):
            timestamp = min(media_duration, max(0.0, start + (end - start) * fraction))
            frame_index = index_at(timestamp)
            samples.append({
                "shot_id": span["shot_id"],
                "frame_index": frame_index,
                "timestamp_seconds": round(times[frame_index], 3),
                "phase": phase,
                "localization": "rendered_timeline" if exact else "approximate",
            })
    for spike in spikes:                                     # SEM-017: neighbouring-frame bursts
        for k, phase in ((spike - 1, "suspicious-before"), (spike, "suspicious"), (spike + 1, "suspicious-after")):
            if 0 <= k < count:
                owner = next((sp["shot_id"] for sp in spans if sp["start_s"] <= times[k] < sp["end_s"]),
                             spans[-1]["shot_id"] if spans else None)
                samples.append({"shot_id": owner, "frame_index": k, "timestamp_seconds": round(times[k], 3),
                                "phase": phase, "localization": "rendered_timeline" if exact else "approximate"})
    samples = sorted({s["frame_index"]: s for s in samples}.values(), key=lambda s: s["frame_index"])
    frames: list[tuple[dict[str, Any], Any]] = []
    for sample in samples:
        capture.set(cv2.CAP_PROP_POS_FRAMES, sample["frame_index"])
        ok, frame = capture.read()
        if ok:
            frames.append((sample, frame))
    capture.release()
    if not frames:
        raise ValueError("candidate video has no sampled frames")
    tile_width, tile_height, columns = 240, 150, 3
    rows = (len(frames) + columns - 1) // columns
    sheet = np.full((rows * tile_height, columns * tile_width, 3), 18, dtype=np.uint8)
    for slot, (sample, frame) in enumerate(frames):
        row, column = divmod(slot, columns)
        scale_to_fit = min(tile_width / frame.shape[1], (tile_height - 24) / frame.shape[0])
        width, height = max(1, round(frame.shape[1] * scale_to_fit)), max(1, round(frame.shape[0] * scale_to_fit))
        resized = cv2.resize(frame, (width, height))
        x = column * tile_width + (tile_width - width) // 2
        y = row * tile_height + 24 + (tile_height - 24 - height) // 2
        sheet[y:y + height, x:x + width] = resized
        label = f'{sample["shot_id"]} · {sample["phase"]} · {sample["timestamp_seconds"]:.2f}s'
        cv2.putText(sheet, label, (column * tile_width + 6, row * tile_height + 16), cv2.FONT_HERSHEY_SIMPLEX,
                    0.38, (235, 235, 235), 1, cv2.LINE_AA)
    if not cv2.imwrite(str(destination), sheet):
        raise RuntimeError("failed to write shot-aware VLM contact sheet")
    tile_scale = min(min(tile_width / f.shape[1], (tile_height - 24) / f.shape[0]) for _, f in frames)
    for sample, frame in frames:
        sample["tile_scale"] = round(tile_scale, 4)
    return [sample for sample, _ in frames]


def _detail_frames(path: Path, directory: Path, samples: list[dict[str, Any]]) -> list[tuple[dict, Path]]:
    """SEM-018: one mid frame per shot at useful resolution (long side <= DETAIL_LONG_SIDE), so a small required
    logo/product is not judged from a 240x150 tile."""
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return []
    out: list[tuple[dict, Path]] = []
    try:
        for sample in [s for s in samples if s["phase"] == "mid"][:MAX_DETAILS]:
            capture.set(cv2.CAP_PROP_POS_FRAMES, sample["frame_index"])
            ok, frame = capture.read()
            if not ok:
                continue
            scale = min(1.0, DETAIL_LONG_SIDE / max(frame.shape[:2]))
            if scale < 1.0:
                frame = cv2.resize(frame, (round(frame.shape[1] * scale), round(frame.shape[0] * scale)),
                                   interpolation=cv2.INTER_AREA)
            dst = directory / f"detail_{sample['shot_id']}_{sample['frame_index']}.jpg"
            if cv2.imwrite(str(dst), frame):
                out.append(({**sample, "phase": "detail", "detail_scale": round(scale, 4)}, dst))
    finally:
        capture.release()
    return out


def analyze_video(*, candidate: Candidate, plan: Plan, brief: Brief, client: FalClient, samples: int = 6) -> tuple[dict[str, Any], ToolCall]:
    """Ask a VLM for JSON grounded in sampled frames; do not turn prose into a score locally."""
    from shutil import copyfile
    from core.fileops import sha256_file
    source = Path(candidate.asset_uri)
    if not source.is_file():
        raise ValueError("multimodal evaluation requires a local candidate video")
    original_hash = sha256_file(source)
    with tempfile.TemporaryDirectory(prefix="semantic-vlm-") as directory:
        video = Path(directory) / ("source" + source.suffix)
        copyfile(source, video)
        if sha256_file(video) != original_hash:
            raise ValueError("candidate source changed while preparing samples")
        sheet = Path(directory) / "frames.jpg"
        from core.rendered import rendered_spans
        sampled_frames = _shot_aware_contact_sheet(video, sheet, plan, rendered_spans(candidate)) if plan.shots else [
            {"shot_id": None, "frame_index": index, "timestamp_seconds": None, "phase": "uniform"}
            for index in _contact_sheet(video, sheet, samples)
        ]
        indexes = [sample["frame_index"] for sample in sampled_frames]
        details = (_detail_frames(video, Path(directory), sampled_frames)
                   if plan.shots and plan.must_keep and min(s.get("tile_scale", 1.0) for s in sampled_frames) < 0.5
                   else [])
        capture = cv2.VideoCapture(str(video))
        frame_count = max(1, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
        media_fps = capture.get(cv2.CAP_PROP_FPS) or 1.0
        capture.release()
        coverage = _coverage(sampled_frames, max(0.0, (frame_count - 1) / media_fps))
        prompt = (
            "Evaluate this labelled contact sheet against the brief and preservation targets. Return JSON only with "
            "coverage (0..1), engagement (0..1), evidence, frame_observations, and creative_findings. "
            "Each frame_observation needs frame_index from " + json.dumps(indexes) + " and labels. "
            "Each creative_finding must include shot_id and timestamp_seconds copied exactly from sampled_frames, "
            "category, severity (info|warn|fail), confidence (0..1), observable evidence, a specific correction, "
            "and must_remain_unchanged. Allowed categories are product_identity, brand_consistency, "
            "visual_continuity, narrative_coherence, originality, commercial_authenticity, commercial_appeal, creative_appeal, generic_ai_cliche, "
            "generic_stock_imagery, excessive_visual_effects, repetition, repetitive_composition, unnecessary_visual_complexity, "
            "unnecessary_spectacle. Return no finding for intentional "
            "stylisation unless it harms the stated brief. Do not assess physics, geometry, lighting physics, motion defects, "
            "or on-screen text/spelling; those are owned by other evaluators. Captions are never proof of product identity. "
            "Frames labelled suspicious are bursts around an abrupt change: look for short artefacts there. "
            "Images after the first are full-resolution detail frames for small logos/products. "
            "sampled_frames: " + json.dumps(sampled_frames) + ". Brief: " + brief.text + "; plan: " + plan.concept +
            "; must keep: " + json.dumps(plan.must_keep)
        )
        from core.requirements import essential_visual_requirements
        essentials = essential_visual_requirements(brief)
        if essentials:
            prompt += ("\nFor these explicit requirements, also return essential_visual_checks, an array of "
                       "{id, holds: true|false|null, evidence: string, frame_indices: integer array}. "
                       "Use only sampled frame indices. Use null if the samples are insufficient, including to "
                       "establish an omission. Required visual evidence: " + json.dumps(essentials))
        started = time.perf_counter()
        args = vision_arguments(prompt=prompt, image_urls=["PENDING_UPLOAD"] * (1 + len(details)))
        require_transfer_preflight(getattr(client, "gw", None),
            cost_estimate_usd=getattr(client, "cost_estimate_usd", None), image_count=1 + len(details))
        args["image_urls"] = [client.upload_file(str(sheet)), *[client.upload_file(str(p)) for _, p in details]]
        result = client.subscribe(VLM_ENDPOINT, args)
        latency_ms = round((time.perf_counter() - started) * 1000)
    from core.providers import GatewayFalClient
    raw = vision_output(result, allow_mapping=not isinstance(client, GatewayFalClient))
    if isinstance(raw, Mapping):
        analysis = dict(raw)
    elif isinstance(raw, str):
        analysis = json.loads(raw.removeprefix("```json").removesuffix("```").strip())
    else:
        raise ValueError("VLM response omitted JSON analysis")
    if not source.is_file() or sha256_file(source) != original_hash:
        raise ValueError("candidate source changed during evaluation")
    analysis["source_sha256"] = original_hash
    analysis["creative_sampled_frames"] = sampled_frames
    analysis["detail_frames"] = [d for d, _ in details]
    analysis["sampling_coverage"] = coverage            # SEM-017: what was NOT looked at is explicit
    analysis["evaluated_resolution"] = {"tile_scale": min((s.get("tile_scale", 1.0) for s in sampled_frames),
                                                          default=None),
                                        "detail_frames": len(details)}
    call = ToolCall(tool=VLM_ENDPOINT, arguments={"model": VLM_MODEL, "sampled_frames": sampled_frames},
                    result={"coverage": analysis.get("coverage"), "engagement": analysis.get("engagement"), "evidence": analysis.get("evidence")},
                    duration_ms=latency_ms, cost_usd=result.get("cost_usd"))
    return analysis, call
