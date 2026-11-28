"""Minimal frame-sampled VLM evaluator; scores are accepted only with its frame evidence."""

from __future__ import annotations

import json
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from core.schemas import Brief, Candidate, Plan, ToolCall

VLM_ENDPOINT = "fal-ai/any-llm/vision"
VLM_MODEL = "google/gemini-2.5-flash"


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


def _shot_aware_contact_sheet(path: Path, destination: Path, plan: Plan) -> list[dict[str, Any]]:
    """Build one compact, labelled sheet with early/mid/late evidence for each planned shot."""
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"cannot decode candidate video: {path}")
    count = max(1, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
    fps = capture.get(cv2.CAP_PROP_FPS) or 1.0
    media_duration = max(0.0, (count - 1) / fps)
    planned_duration = sum(shot.duration_s for shot in plan.shots)
    scale = media_duration / planned_duration if planned_duration > 0 else 1.0
    samples: list[dict[str, Any]] = []
    cursor = 0.0
    for shot in plan.shots:
        duration = shot.duration_s * scale
        for phase, fraction in (("early", 0.2), ("mid", 0.5), ("late", 0.8)):
            timestamp = min(media_duration, max(0.0, cursor + duration * fraction))
            frame_index = min(count - 1, max(0, round(timestamp * fps)))
            samples.append({
                "shot_id": shot.shot_id,
                "frame_index": frame_index,
                "timestamp_seconds": round(frame_index / fps, 3),
                "phase": phase,
            })
        cursor += duration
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
    return [sample for sample, _ in frames]


def analyze_video(*, candidate: Candidate, plan: Plan, brief: Brief, client: FalClient, samples: int = 6) -> tuple[dict[str, Any], ToolCall]:
    """Ask a VLM for JSON grounded in sampled frames; do not turn prose into a score locally."""
    video = Path(candidate.asset_uri)
    if not video.is_file():
        raise ValueError("multimodal evaluation requires a local candidate video")
    with tempfile.TemporaryDirectory(prefix="semantic-vlm-") as directory:
        sheet = Path(directory) / "frames.jpg"
        sampled_frames = _shot_aware_contact_sheet(video, sheet, plan) if plan.shots else [
            {"shot_id": None, "frame_index": index, "timestamp_seconds": None, "phase": "uniform"}
            for index in _contact_sheet(video, sheet, samples)
        ]
        indexes = [sample["frame_index"] for sample in sampled_frames]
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
            "sampled_frames: " + json.dumps(sampled_frames) + ". Brief: " + brief.text + "; plan: " + plan.concept +
            "; must keep: " + json.dumps(plan.must_keep)
        )
        started = time.perf_counter()
        result = client.subscribe(VLM_ENDPOINT, {
            "model": VLM_MODEL,
            "prompt": prompt,
            "image_urls": [client.upload_file(str(sheet))],
            "sampled_frames": sampled_frames,
        })
        latency_ms = round((time.perf_counter() - started) * 1000)
    raw = result.get("output") or result.get("text") or result.get("response")
    if isinstance(raw, Mapping):
        analysis = dict(raw)
    elif isinstance(raw, str):
        analysis = json.loads(raw.removeprefix("```json").removesuffix("```").strip())
    else:
        raise ValueError("VLM response omitted JSON analysis")
    analysis["source_sha256"] = __import__("hashlib").sha256(video.read_bytes()).hexdigest()
    analysis["creative_sampled_frames"] = sampled_frames
    call = ToolCall(tool=VLM_ENDPOINT, arguments={"model": VLM_MODEL, "sampled_frames": sampled_frames},
                    result={"coverage": analysis.get("coverage"), "engagement": analysis.get("engagement"), "evidence": analysis.get("evidence")},
                    duration_ms=latency_ms, cost_usd=result.get("cost_usd"))
    return analysis, call
