"""Documented OpenRouter vision wire subset; no transport or authorization.

Source: https://fal.ai/models/openrouter/router/vision/api (2026-12-03).
These local bounds are safety limits, not provider capability or price claims.
"""
from __future__ import annotations

from collections.abc import Mapping

VLM_ENDPOINT = "openrouter/router/vision"
VLM_MODEL = "google/gemini-2.5-flash"
MAX_OUTPUT_TOKENS = 4096
MAX_PROMPT_CHARS = 100_000
MAX_IMAGES = 64
MAX_RESPONSE_CHARS = 256_000


def vision_arguments(*, prompt, image_urls, model=VLM_MODEL, system_prompt=None,
                     max_tokens=MAX_OUTPUT_TOKENS):
    """Construct only documented fields; do not transmit local trace metadata."""
    if not isinstance(model, str) or not model.strip() or len(model) > 200:
        raise ValueError("Invalid vision model")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError("Invalid or oversized vision prompt")
    if system_prompt is not None and (not isinstance(system_prompt, str) or
                                     len(system_prompt) > MAX_PROMPT_CHARS):
        raise ValueError("Invalid vision system prompt")
    if type(max_tokens) is not int or not 1 <= max_tokens <= MAX_OUTPUT_TOKENS:
        raise ValueError("Invalid vision output token limit")
    if not isinstance(image_urls, (list, tuple)) or not 1 <= len(image_urls) <= MAX_IMAGES:
        raise ValueError("Invalid vision image count")
    if any(not isinstance(url, str) or not url.strip() for url in image_urls):
        raise ValueError("Missing image location")
    args = {"model": model, "prompt": prompt, "image_urls": list(image_urls),
            "max_tokens": max_tokens, "enable_web_search": False}
    if system_prompt is not None:
        args["system_prompt"] = system_prompt
    return args


def vision_output(response, *, allow_mapping=False):
    """Reject incomplete/error envelopes even when they contain plausible output.

    Mapping output is only for legacy injected semantic test clients. The
    documented provider output is a string; no inferred cost is returned.
    """
    if not isinstance(response, Mapping) or response.get("error") or response.get("partial"):
        raise ValueError("Vision response missing or incomplete")
    value = response.get("output")
    if isinstance(value, str) and value.strip() and len(value) <= MAX_RESPONSE_CHARS:
        return value
    if allow_mapping and isinstance(value, Mapping):
        return dict(value)
    raise ValueError("Vision response omitted bounded output")
