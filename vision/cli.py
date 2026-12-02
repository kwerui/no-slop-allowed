"""CLI interface for standalone ``vision/`` testing and inspection.

Usage:
    python -m vision analyze path/to/video.mp4 --target-aspect 9:16 --correct --json-out report.json
    python -m vision analyze clip.mp4 --gate          # quality gate: nonzero exit on a failure (VIS-019)

Exit status: diagnostic mode (default) always 0 when the analysis ran - the report is the result. With --gate:
0 = no error-severity issue and a physically consistent verdict; 3 = an error-severity issue or a
likely_impossible/inconsistent verdict (or a rejected correction); 4 = not verified (abstain).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import evaluate_and_correct
from .schemas import CandidateMedia, CinematographyIntent, VisionOptions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vision", description="Physics & Computational Cinematography module")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_an = sub.add_parser("analyze", help="Analyze media and optionally render deterministic corrections")
    p_an.add_argument("path", help="Path to candidate image or video")
    p_an.add_argument("--asset-id", default="cli-asset", help="Candidate asset identifier")
    p_an.add_argument("--target-aspect", default=None, help="Target aspect ratio (e.g. 16:9, 9:16, 1:1)")
    p_an.add_argument("--lighting-mood", default="neutral", choices=["neutral", "high_key", "low_key", "moody", "stylised"])
    p_an.add_argument("--color-style", default="natural", choices=["natural", "warm", "cool", "monochrome", "stylised"])
    p_an.add_argument("--correct", action="store_true", help="Render deterministic corrections and verify improvement")
    p_an.add_argument("--output-dir", default=None, help="Directory for corrected output media")
    p_an.add_argument("--max-frames", type=int, default=24, help="Max sampled frames for video analysis")
    p_an.add_argument("--reference", action="append", default=[], help="Optional reference media path for continuity")
    p_an.add_argument("--json-out", default=None, help="Write full VisionReport JSON to path")
    p_an.add_argument("--gate", action="store_true",
                      help="quality gate: exit 3 on an error issue/inconsistent verdict, 4 when not verified")

    args = parser.parse_args(argv)

    cand = CandidateMedia(
        asset_id=args.asset_id,
        path=args.path,
        reference_paths=args.reference,
    )
    intent = CinematographyIntent(
        target_aspect_ratio=args.target_aspect,
        lighting_mood=args.lighting_mood,
        color_style=args.color_style,
    )
    opts = VisionOptions(
        apply_corrections=args.correct,
        output_dir=args.output_dir,
        max_frames=args.max_frames,
    )

    report = evaluate_and_correct(cand, intent=intent, options=opts)
    payload = report.model_dump(exclude={"plan"})
    text = json.dumps(payload, indent=2, ensure_ascii=False)

    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report.model_dump(), indent=2, ensure_ascii=False))
    print(text)
    return gate_exit(report) if args.gate else 0


GATE_FAIL, GATE_UNVERIFIED = 3, 4


def gate_exit(report) -> int:
    """VIS-019: the gate decision for one VisionReport (diagnostics are unchanged; only the exit code)."""
    if (any(i.severity == "error" for i in report.issues)
            or report.physical_status in ("likely_impossible", "inconsistent")
            or (report.correction is not None and not report.correction.accepted)):
        return GATE_FAIL
    if report.physical_status == "abstain":
        return GATE_UNVERIFIED
    return 0


if __name__ == "__main__":
    sys.exit(main())
