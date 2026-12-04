"""Offline validation of the migrated OpenRouter vision wire contract at the two call sites whose wire fields
were not yet exercised through the Gateway: Artistic model observations and the Vision slop critic.
Core analyzers and Semantic are covered in test_artistic_and_analyzers / test_semantic_core_integration.
Fake transports only; no network, upload or paid request."""
import json
from pathlib import Path

import numpy as np
import pytest

from core.analyzers import GatewayVLM
from core.providers import SpendingPolicy, SyncGateway
from core.schemas import Plan, Shot
from core.vlm_contract import MAX_OUTPUT_TOKENS, VLM_ENDPOINT, VLM_MODEL
from tests.test_artistic_and_analyzers import VLMTransport, _in_run

DOCUMENTED = {"model", "prompt", "image_urls", "max_tokens", "enable_web_search"}
TEST_POLICY = dict(paid_authorized=True, uploads_authorized=True, max_total_usd=2, max_requests=20,
                   allow_unpriced=True, purpose="test")
PRODUCTION_UNPRICED = dict(paid_authorized=True, uploads_authorized=True, max_total_usd=10, max_requests=20)


class Recording(VLMTransport):
    def __init__(self, output):
        super().__init__()
        self.uploads, self.output = [], output

    async def upload(self, path):
        self.uploads.append(path)
        return await super().upload(path)

    async def result(self, endpoint, rid):
        from core.analyzers import OCR_ENDPOINT
        from core.providers import TransportResult
        if endpoint == OCR_ENDPOINT:              # the OCR provider answers {"results": "<text>"} at top level
            return TransportResult(output=dict(self.output))
        return TransportResult(output={"output": json.dumps(self.output)})


def _plan():
    return Plan(brief_id="b", concept="red flower film", format="ad", duration_s=2,
                shots=[Shot(shot_id="s1", duration_s=2, description="red flower opens")])


def _wire(arguments):
    assert set(arguments) - {"system_prompt"} == DOCUMENTED
    assert arguments["model"] == VLM_MODEL and arguments["max_tokens"] == MAX_OUTPUT_TOKENS
    assert arguments["enable_web_search"] is False
    assert all(u.startswith("https://cdn/") for u in arguments["image_urls"])


def test_artistic_model_observations_use_the_migrated_wire_contract(tmp_path):
    from core.artistic import model_observations
    frame = tmp_path / "f.png"
    frame.write_bytes(b"offline fixture")
    t = Recording({"scores": [{"dimension": "visual_composition", "score": 4, "rationale": "fixture",
                               "confidence": 0.5}]})

    def work(**kw):
        return model_observations([frame], _plan(), GatewayVLM(SyncGateway.current()))
    obs, gw = _in_run(t, SpendingPolicy(**TEST_POLICY), work)
    (endpoint, arguments), = t.calls
    assert endpoint == VLM_ENDPOINT
    _wire(arguments)
    assert [(o.dimension, o.source) for o in obs] == [("visual_composition", "model_prediction")]


def test_artistic_unpriced_production_vlm_refuses_before_transfer(tmp_path):
    from core.artistic import model_observations
    frame = tmp_path / "f.png"
    frame.write_bytes(b"offline fixture")
    t = Recording({"scores": []})

    def work(**kw):
        return model_observations([frame], _plan(), GatewayVLM(SyncGateway.current()))
    with pytest.raises(RuntimeError, match="verified request cost bound unavailable"):
        _in_run(t, SpendingPolicy(**PRODUCTION_UNPRICED), work)
    assert t.uploads == [] and t.calls == []


def _frames():
    return [("s1", [np.full((90, 160, 3), 120, np.uint8)] * 2)]


@pytest.mark.parametrize("policy, measured", [(TEST_POLICY, True), (PRODUCTION_UNPRICED, False)])
def test_vision_slop_critic_wire_contract_and_unpriced_production_refusal(tmp_path, monkeypatch, policy, measured):
    from vision.vlm_critic import run_vlm_shot_slop_critic
    monkeypatch.delenv("SLON_VISION_VLM", raising=False)
    monkeypatch.delenv("SLON_VLM_APP", raising=False)
    t = Recording({"physical_plausibility": 0.9, "composition_appeal": 0.8, "character_consistency": 0.9,
                   "severe_slop": False, "shots": [{"shot_id": "s1", "score": 0.9, "issues": [], "fix": ""}]})

    def work(**kw):
        return run_vlm_shot_slop_critic(_frames(), tmp_path / "sheet.jpg", style="ad", timeout_s=30)
    critique, gw = _in_run(t, SpendingPolicy(**policy), work)
    if measured:
        (endpoint, arguments), = t.calls
        assert endpoint == VLM_ENDPOINT and "system_prompt" in arguments
        _wire(arguments)
        assert critique.state == "MEASURED"
    else:
        # Vision production has no admitted per-request price yet: refused before any upload (NOT_VERIFIED)
        assert t.uploads == [] and t.calls == [] and gw.admitted_requests == 0
        assert critique.state == "NOT_VERIFIED" and "cost bound unavailable" in critique.error
