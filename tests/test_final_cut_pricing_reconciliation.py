"""Final-cut evaluator pricing reconciliation (CR-031, Core part), offline. The local fake transport is the
existing `VLMTransport` fixture: it makes no network request and marks itself paid only so the Gateway applies
production pricing. Nothing is spent or uploaded.

Creative's admitted quote (creative.route_selection.validate_paid_routes) covers asset generation and asset-level
evaluation. Core's final-cut evaluator is NOT in that quote. These tests pin what that means today:
- the default final-cut analyzers (core.analyzers.default -> GatewayVLM without a price) transfer nothing and
  admit no request in a production run, so they cannot spend outside the admitted quote;
- textcheck's final-cut OCR is unpriced unless an operator sets SLON_OCR_COST_USD; then it is still charged
  against the SAME run Gateway, whose total cap it cannot exceed. A refusal now happens BEFORE the frame is
  uploaded (reproduced first: the frame was uploaded, then the OCR request refused).
Consequence (recorded in the handoff): a paid production run cannot be ACCEPTED until Core prices final-cut
evaluation from admitted, fingerprint-bound prices. That is a Core change, not made here."""
import pytest

from core.providers import SpendingPolicy
from tests.test_artistic_and_analyzers import _in_run
from tests.test_vlm_migration_sites import PRODUCTION_UNPRICED, Recording


def test_default_final_cut_analyzers_refuse_before_any_transfer(tmp_path):
    from core.analyzers import default
    from core.evaluation import Question
    image = tmp_path / "cut.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    transport = Recording({"answers": []})

    def work():
        analyzers = default()
        assert analyzers.inspect_image is not None                    # a run Gateway is reachable
        outcomes = []
        for probe in (lambda: analyzers.ocr(image),
                      lambda: analyzers.inspect_image(image, [Question("c@s1", "composition", "subject", "s1")]),
                      lambda: analyzers.identity(image, [image])):
            try:
                outcomes.append(probe())
            except Exception as error:                                # noqa: BLE001 - refusal is the outcome
                outcomes.append(error)
        return outcomes
    _, gateway = _in_run(transport, SpendingPolicy(**PRODUCTION_UNPRICED), work)
    assert transport.uploads == [] and transport.calls == []
    assert gateway.admitted_requests == 0
    assert gateway.spent_usd() == 0


@pytest.mark.parametrize("declared", [None, "0.25"])
def test_final_cut_ocr_cannot_spend_beyond_the_run_cap(tmp_path, monkeypatch, declared):
    import textcheck
    png = tmp_path / "frame.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    if declared is None:
        monkeypatch.delenv("SLON_OCR_COST_USD", raising=False)
    else:
        monkeypatch.setenv("SLON_OCR_COST_USD", declared)              # above the 0.10 run cap below
    transport = Recording({"results": "fixture"})
    policy = SpendingPolicy(**{**PRODUCTION_UNPRICED, "max_total_usd": 0.10})

    def work():
        try:
            return textcheck._fal_ocr(png)
        except Exception as error:                                    # noqa: BLE001 - refusal is the outcome
            return error
    outcome, gateway = _in_run(transport, policy, work)
    assert isinstance(outcome, Exception)
    assert transport.uploads == [] and transport.calls == []
    assert gateway.spent_usd() == 0


def test_priced_final_cut_ocr_within_the_cap_still_runs(tmp_path, monkeypatch):
    """Positive control: the early refusal does not block a priced request that fits the run cap."""
    import textcheck
    png = tmp_path / "frame.png"
    png.write_bytes(bytes.fromhex("89504e470d0a1a0a") + b"fixture")
    monkeypatch.setenv("SLON_OCR_COST_USD", "0.05")
    transport = Recording({"results": "fixture"})
    outcome, gateway = _in_run(transport, SpendingPolicy(**{**PRODUCTION_UNPRICED, "max_total_usd": 0.10}),
                               lambda: textcheck._fal_ocr(png))
    assert len(transport.uploads) == 1 and len(transport.calls) == 1
    assert gateway.spent_usd() == pytest.approx(0.05)
