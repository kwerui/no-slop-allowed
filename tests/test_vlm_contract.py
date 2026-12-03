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
