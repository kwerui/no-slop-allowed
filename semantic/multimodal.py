"""Minimal frame-sampled VLM evaluator; scores are accepted only with its frame evidence."""

from __future__ import annotations

import json
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

import cv2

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


def analyze_video(*, candidate: Candidate, plan: Plan, brief: Brief, client: FalClient, samples: int = 6) -> tuple[dict[str, Any], ToolCall]:
    """Ask a VLM for JSON grounded in sampled frames; do not turn prose into a score locally."""
    video = Path(candidate.asset_uri)
    if not video.is_file():
        raise ValueError("multimodal evaluation requires a local candidate video")
    with tempfile.TemporaryDirectory(prefix="semantic-vlm-") as directory:
        sheet = Path(directory) / "frames.jpg"
        indexes = _contact_sheet(video, sheet, samples)
        prompt = (
            "Evaluate this numbered-left-to-right contact sheet against the brief and preservation targets. "
            "Return JSON only with coverage (0..1), engagement (0..1), evidence, and frame_observations. "
            "Each observation needs frame_index from " + json.dumps(indexes) + " and labels. "
            "Brief: " + brief.text + "; plan: " + plan.concept + "; must keep: " + json.dumps(plan.must_keep)
        )
        started = time.perf_counter()
        result = client.subscribe(VLM_ENDPOINT, {"model": VLM_MODEL, "prompt": prompt, "image_urls": [client.upload_file(str(sheet))]})
        latency_ms = round((time.perf_counter() - started) * 1000)
    raw = result.get("output") or result.get("text") or result.get("response")
    if isinstance(raw, Mapping):
        analysis = dict(raw)
    elif isinstance(raw, str):
        analysis = json.loads(raw.removeprefix("```json").removesuffix("```").strip())
    else:
        raise ValueError("VLM response omitted JSON analysis")
    analysis["source_sha256"] = __import__("hashlib").sha256(video.read_bytes()).hexdigest()
    call = ToolCall(tool=VLM_ENDPOINT, arguments={"model": VLM_MODEL, "sampled_frames": indexes},
                    result={"coverage": analysis.get("coverage"), "engagement": analysis.get("engagement"), "evidence": analysis.get("evidence")},
                    duration_ms=latency_ms, cost_usd=result.get("cost_usd"))
    return analysis, call
