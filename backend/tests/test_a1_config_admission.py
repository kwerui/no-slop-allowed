"""AG-006/CR-006/CR-031: the service admits the creative configuration once and workers refuse other bytes."""
import json
from pathlib import Path

import pytest

from backend.service import Service
from backend.store import APIError


def test_service_admits_config_and_records_its_bytes(tmp_path):
    cfg = tmp_path / "creative.json"
    cfg.write_text(json.dumps({"pricing": {"k": {"usd": 0.1, "endpoint": "e", "unit": "clip", "source": "s"}}}),
                   encoding="utf-8")
    service = Service(tmp_path / "root", {"creative_config": str(cfg)})
    assert service.creative_admission["sha256"] and service.creative_admission["live_pricing_complete"]


def test_service_refuses_malformed_config(tmp_path):
    cfg = tmp_path / "creative.json"
    cfg.write_text("[]", encoding="utf-8")
    with pytest.raises(APIError) as error:
        Service(tmp_path / "root", {"creative_config": str(cfg)})
    assert error.value.code == "invalid_settings"


def test_worker_refuses_unadmitted_or_swapped_config(tmp_path):
    from backend.worker import check_admitted_config
    from core.admission import AdmissionError
    cfg = tmp_path / "creative.json"
    cfg.write_text("{}", encoding="utf-8")
    sha = Service(tmp_path / "root", {"creative_config": str(cfg)}).creative_admission["sha256"]
    check_admitted_config({"creative_config": str(cfg), "creative_config_sha256": sha})
    with pytest.raises(AdmissionError, match="not admitted"):
        check_admitted_config({"creative_config": str(cfg)})
    cfg.write_text('{"swapped": true}', encoding="utf-8")
    with pytest.raises(AdmissionError, match="changed after admission"):
        check_admitted_config({"creative_config": str(cfg), "creative_config_sha256": sha})
