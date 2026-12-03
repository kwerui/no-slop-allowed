import pytest
from core.vlm_contract import VLM_ENDPOINT, VLM_MODEL, vision_arguments, vision_output


def test_documented_wire_fields():
    args = vision_arguments(prompt="Inspect frames", image_urls=["https://example.invalid/a.png", "https://example.invalid/b.png"], system_prompt="Return JSON")
    assert VLM_ENDPOINT == "openrouter/router/vision"
    assert args == {"model": VLM_MODEL, "prompt": "Inspect frames", "image_urls": ["https://example.invalid/a.png", "https://example.invalid/b.png"], "system_prompt": "Return JSON", "max_tokens": 4096, "enable_web_search": False}


@pytest.mark.parametrize("change", [{"max_tokens": True}, {"max_tokens": 0}, {"max_tokens": 4097}, {"image_urls": []}, {"image_urls": "a"}, {"image_urls": [None]}, {"image_urls": ["x"] * 65}, {"prompt": ""}, {"prompt": "x" * 100001}, {"model": ""}])
def test_rejects_invalid_payload(change):
    with pytest.raises(ValueError):
        vision_arguments(**({"prompt": "Inspect", "image_urls": ["x"]} | change))


@pytest.mark.parametrize("response", [None, {}, {"output": "{}", "error": "failed"}, {"output": "{}", "partial": True}, {"output": {}}, {"output": " "}, {"output": "x" * 256001}])
def test_rejects_invalid_output(response):
    with pytest.raises(ValueError):
        vision_output(response)


def test_valid_response_and_injected_mapping():
    assert vision_output({"output": "{}", "usage": {"cost": 0.01}}) == "{}"
    assert vision_output({"output": {"coverage": .5}}, allow_mapping=True) == {"coverage": .5}



def _sync(*, paid=True, authorized=True, uploads=True, cap=10, allow_unpriced=False, purpose="production", request_cap=20):
    from types import SimpleNamespace as S
    policy = S(paid_authorized=authorized, uploads_authorized=uploads, max_call_usd=cap,
        max_total_usd=cap, unknown_cost_usd=1, allow_unpriced=allow_unpriced,
        purpose=purpose, max_requests=request_cap)
    return S(ctx=S(gateway=S(paid=paid, spending=policy, spent_usd=lambda: 0,
                             admitted_requests=0)))


@pytest.mark.parametrize("sync,cost", [
    (_sync(authorized=False), 1),
    (_sync(uploads=False), 1),
    (_sync(), None),
    (_sync(cap=.5), 1),
    (_sync(request_cap=2), 1),
    (_sync(allow_unpriced=True), None),
])
def test_preflight_refuses_before_transfer(sync, cost):
    from core.vlm_contract import require_transfer_preflight
    with pytest.raises(RuntimeError):
        require_transfer_preflight(sync, cost_estimate_usd=cost, image_count=2)


def test_preflight_diagnostic_and_offline_compatibility():
    from core.vlm_contract import require_transfer_preflight
    require_transfer_preflight(_sync(allow_unpriced=True, purpose="test"), cost_estimate_usd=None, image_count=2)
    require_transfer_preflight(_sync(paid=False), cost_estimate_usd=None, image_count=2)
    require_transfer_preflight(None, cost_estimate_usd=None, image_count=2)


def test_preflight_rejects_retired_override(monkeypatch):
    from core.vlm_contract import require_transfer_preflight
    monkeypatch.setenv("SLON_VLM_APP", "fal-ai/any-llm/vision")
    with pytest.raises(ValueError):
        require_transfer_preflight(None, cost_estimate_usd=None, image_count=1)
