"""HAPE request/spend exposure (HAPE-015, A part): enumerates the extra LLM calls HAPE may make so the existing
core.admission.exposure_bound / admit_live gate reserves them. Unpriced routes stay unknown and block live work."""
from __future__ import annotations

from core.admission import exposure_bound


def hape_exposure(shot_stages: list[tuple[str, str]], *, config, expand_usd: float | None,
                  judge_usd: float | None, max_attempts: int = 1, with_expand: bool = True,
                  with_judge: bool = True, staging: int = 0, staging_usd: float | None = None) -> dict:
    """shot_stages: generative (shot_id, stage) pairs HAPE prepares. Worst case per pair: one expansion, one
    judge pass, `hape_max_prompt_revisions` re-expansions each re-judged, and per shot the allowed repairs
    (one re-expansion + one judge each). Disabled HAPE contributes nothing."""
    if not config.hape_enabled:
        return exposure_bound([])
    revisions = config.hape_max_prompt_revisions
    shots = sorted({s for s, _ in shot_stages})
    per_pair = 1 + revisions
    repairs = config.hape_max_prompt_repairs_per_shot * len(shots)
    items = [{"kind": "planning", "route": "hape.expand", "count": len(shot_stages) * per_pair + repairs,
              "usd_each": expand_usd, "max_attempts": max_attempts},
             {"kind": "evaluation", "route": "hape.verify", "count": len(shot_stages) * per_pair + repairs,
              "usd_each": judge_usd, "max_attempts": max_attempts}]
    # one staging-only judge call per prepared stage of a declared same-intent execution staging
    items.append({"kind": "evaluation", "route": "hape.staging_verify", "count": staging,
                  "usd_each": staging_usd, "max_attempts": max_attempts})
    use = {"hape.expand": with_expand, "hape.verify": with_judge, "hape.staging_verify": staging > 0}
    return exposure_bound([i for i in items if i["count"] > 0 and use[i["route"]]])
