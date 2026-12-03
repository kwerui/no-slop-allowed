"""Exact time arithmetic: rational FPS and integer ticks.

A tick is one output frame: ticks_per_second == fps. All durations and offsets in
timeline.json are integer ticks; seconds are derived only when talking to FFmpeg.
"""

from __future__ import annotations

import math
from fractions import Fraction

from .errors import CompileError

MAX_FPS = Fraction(240)


def to_fraction(value) -> Fraction:
    """Convert JSON-ish input to an exact Fraction.

    Floats go through repr() so 0.1 becomes 1/10, not the binary approximation.
    Accepts "30000/1001", "29.97", 2.5, 3, {"num": 30000, "den": 1001}.
    """
    if isinstance(value, bool):
        raise CompileError(f"expected a number, got boolean {value!r}")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CompileError(f"non-finite number {value!r}")
        return Fraction(repr(value))
    if isinstance(value, str):
        try:
            return Fraction(value.strip())
        except (ValueError, ZeroDivisionError) as exc:
            raise CompileError(f"cannot parse number {value!r}") from exc
    if isinstance(value, dict) and "num" in value and "den" in value:
        try:
            return Fraction(int(value["num"]), int(value["den"]))
        except (ValueError, TypeError, ZeroDivisionError) as exc:
            raise CompileError(f"cannot parse rational {value!r}") from exc
    raise CompileError(f"expected a number, got {type(value).__name__}")


def parse_fps(value) -> Fraction:
    fps = to_fraction(value)
    if fps <= 0 or fps > MAX_FPS:
        raise CompileError(f"fps must be in (0, {MAX_FPS}], got {value!r}")
    return fps


def round_half_up(value: Fraction) -> int:
    return math.floor(value + Fraction(1, 2))


def seconds_to_ticks(seconds, fps: Fraction) -> int:
    return round_half_up(to_fraction(seconds) * fps)


def frame_span(start, end, fps: Fraction) -> int:
    """Allocate a span by rounding its cumulative boundaries."""
    return seconds_to_ticks(end,fps)-seconds_to_ticks(start,fps)


def ticks_to_seconds(ticks: int, fps: Fraction) -> Fraction:
    return Fraction(ticks) / fps


def floor_ticks(seconds: Fraction, fps: Fraction) -> int:
    return math.floor(seconds * fps)


def fmt_decimal(value: Fraction, places: int = 6) -> str:
    """Deterministic decimal string, rounded half up (FFmpeg-friendly, no exponent)."""
    scaled = round_half_up(abs(value) * 10**places)
    sign = "-" if value < 0 and scaled else ""
    whole, frac = divmod(scaled, 10**places)
    if places == 0:
        return f"{sign}{whole}"
    return f"{sign}{whole}.{frac:0{places}d}"


def fps_str(fps: Fraction) -> str:
    return f"{fps.numerator}/{fps.denominator}"


def ticks_to_samples(ticks: int, fps: Fraction, sample_rate: int) -> int:
    return round_half_up(Fraction(ticks) * sample_rate / fps)
