"""HAPE-020 (H6): the P0 fixture benchmark is reproducible, labels every record as fake, records blocked arms
explicitly and cannot be read as a quality comparison."""
import asyncio
import json

from creative.experiments.hape_fixture_benchmark import run, stable_view
from creative.experiments.hape_offline import fixture


def test_hape_020_fixture_benchmark_is_reproducible_labelled_and_makes_no_quality_claim(tmp_path):
    fx = fixture(tmp_path / "fixture")                 # one plan for every arm and both runs (Core plan ids are random)
    first = asyncio.run(run(tmp_path / "one", fx=fx))
    written = json.loads((tmp_path / "one" / "benchmark.json").read_text(encoding="utf-8"))
    second = asyncio.run(run(tmp_path / "two", fx=fx))
    assert stable_view(first) == stable_view(second)
    assert first["arms"]["B"]["state"] == first["arms"]["C"]["state"] == "BLOCKED_OFFLINE"
    assert {a: first["arms"][a]["state"] for a in "ADE"} == dict.fromkeys("ADE", "EXECUTED_FIXTURE")
    recs = first["records"]
    assert all(r["label"].startswith("FAKE_PROVIDER_FIXTURE") and r["quality_claim"] is None for r in recs)
    a = {r["stage"]: r for r in recs if r["arm"] == "A"}
    d = {r["stage"]: r for r in recs if r["arm"] == "D"}
    for stage in ("keyframe", "motion"):
        assert a[stage]["prompt_mode"] == "legacy" and d[stage]["prompt_mode"] == "structured"
        assert a[stage]["prompt_sha256"] != d[stage]["prompt_sha256"]       # the prompts differ ...
        assert a[stage]["media_sha256"] == d[stage]["media_sha256"]         # ... the fake media do not
        assert d[stage]["compiled_fingerprint"] and d[stage]["schema_sha256"]
        # recorded bound = the route's own estimate; the FLUX edit route is unpriced, so unknown stays None
        assert d[stage]["cost_bound_usd"] == fx["routes"][stage].cost_estimate_usd == a[stage]["cost_bound_usd"]
        assert d[stage]["native_expansion"] == ({"enable_prompt_expansion": False} if stage == "keyframe" else {})
    e = [r for r in recs if r["arm"] == "E"]
    assert [r["stage"] for r in e] == ["keyframe", "motion", "motion"] and e[-1]["parent_prompt_version"]
    assert e[-1]["final_candidate_is_child"] is True
    assert "no quality comparison" in first["conclusion"]
    assert written["arms"] == first["arms"] and (tmp_path / "one" / "benchmark.csv").stat().st_size > 0
