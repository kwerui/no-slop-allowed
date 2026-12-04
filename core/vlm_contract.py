"""Documented OpenRouter vision wire subset; no transport or authorization.

Source: https://fal.ai/models/openrouter/router/vision/api (2026-12-03).
These local bounds are safety limits, not provider capability or price claims.

Model: google/gemini-2.5-flash has no live OpenRouter endpoint (openrouter.ai/api/v1/models/google/gemini-2.5-flash/
endpoints returned none on 2026-12-03), so every evaluation would fail. anthropic/claude-haiku-5.5 is served at one
uniform per-token price by every provider listed, which lets a request upper bound be stated honestly.
Envelope: the largest request any caller builds is 7 images (semantic contact sheet + 6 detail frames); priced
per-request bounds assume at most MAX_IMAGES images and MAX_PROMPT_CHARS characters each of prompt and system.
"""
from __future__ import annotations

from collections.abc import Mapping
import math
import os

VLM_ENDPOINT = "openrouter/router/vision"
VLM_MODEL = "anthropic/claude-haiku-5.5"
MAX_OUTPUT_TOKENS = 4096
MAX_PROMPT_CHARS = 32_000
MAX_IMAGES = 8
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


def ocr_output(response):
    """The OCR text of a complete provider envelope (BUG-15). A missing, partial or errored envelope, or one
    without a string `results`, is an evaluation failure, never an empty successful read. An empty string
    under `results` is a genuine read of no text."""
    if not isinstance(response, Mapping) or response.get("error") or response.get("partial"):
        raise ValueError("OCR response missing, incomplete or errored")
    value = response.get("results")
    if not isinstance(value, str) or len(value) > MAX_RESPONSE_CHARS:
        raise ValueError("OCR response omitted bounded text results")
    return value


def llm_output(response, *, direct=()):
    """The answer of a complete LLM envelope (BUG-25). An errored or partial envelope, or one without bounded output,
    raises even when it carries plausible content. A mapping that already is the structured answer (it has one of the
    `direct` keys; injected clients) is returned as-is, subject to the same error/partial rejection."""
    if isinstance(response, Mapping):
        if response.get("error") or response.get("partial"):
            raise ValueError("LLM response errored or incomplete")
        if any(k in response for k in direct):
            return dict(response)
        response = response.get("output")
    if isinstance(response, (str, bytes)) and response.strip() and len(response) <= MAX_RESPONSE_CHARS:
        return response
    raise ValueError("LLM response omitted bounded output")


def require_transfer_preflight(sync_gateway, *, cost_estimate_usd, image_count):
    """Early refusal before transfer; Gateway still owns authoritative admission."""
    if os.environ.get("SLON_VLM_APP", VLM_ENDPOINT) != VLM_ENDPOINT:
        raise ValueError("Unsupported vision endpoint override; use the migrated route")
    if type(image_count) is not int or not 1 <= image_count <= MAX_IMAGES:
        raise ValueError("Invalid vision image count")
    require_priced_transfer(sync_gateway, cost_estimate_usd=cost_estimate_usd, image_count=image_count)


def require_priced_transfer(sync_gateway, *, cost_estimate_usd, image_count, endpoint=VLM_ENDPOINT):
    """Endpoint-independent part of the early refusal: authorization, verified price, caps and request
    allowance are checked BEFORE any upload, so a request that would be refused never transfers media."""
    gateway = getattr(getattr(sync_gateway, "ctx", None), "gateway", None)
    if gateway is None:
        return
    policy = gateway.spending
    if not policy.uploads_authorized:
        raise RuntimeError("Evaluation failed: reference transfer not authorized")
    if not gateway.paid:
        return
    if not policy.paid_authorized:
        raise RuntimeError("Evaluation failed: paid execution not authorized")
    cost = cost_estimate_usd
    if cost is None:
        from .final_cut import price
        cost = price(endpoint)                 # admitted final-cut price during that stage (CR-031), else None
    if cost is None:
        if not policy.allow_unpriced or policy.purpose == "production":
            raise RuntimeError("Evaluation failed: verified request cost bound unavailable")
        cost = policy.unknown_cost_usd
    if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
        raise ValueError("Invalid request cost bound")
    if policy.max_call_usd is not None and cost > policy.max_call_usd:
        raise RuntimeError("Evaluation failed: per-call budget insufficient")
    if policy.max_total_usd is not None and gateway.spent_usd() + cost > policy.max_total_usd + 1e-9:
        raise RuntimeError("Evaluation failed: remaining budget insufficient")
    if policy.max_requests is not None and gateway.admitted_requests + image_count + 1 > policy.max_requests:
        raise RuntimeError("Evaluation failed: insufficient request allowance without assuming upload cache hits")
