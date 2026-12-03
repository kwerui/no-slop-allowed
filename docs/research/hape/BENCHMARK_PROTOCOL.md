# HAPE benchmark protocol (HAPE-020)

## P0: offline fixture benchmark (executed)

```
python -m creative.experiments.hape_fixture_benchmark --out outputs/hape-benchmark [--replicates N]
```

**Purpose.** Reproducibility and bookkeeping of the integrated path. **Not a quality experiment.** The fake provider ignores prompts, so the media of different arms are identical fixtures, and no arm can be preferred. Every record carries `label: FAKE_PROVIDER_FIXTURE…` and `quality_claim: null`. The document's conclusion states "no quality comparison is possible".

**Matched conditions.** All arms and replicates share one plan, one reference set, one route set and one evaluator version (`FIXTURE_EVAL/1`). The fixture routes do not support a seed, so no seed is sent and `seed_supported` is recorded as false.

| Arm | Method | P0 state |
|---|---|---|
| A | Recovery baseline: canonical plan instructions through the unchanged production path (HAPE off). Raw-brief prompting is not a production path and is not invented. | EXECUTED_FIXTURE |
| B | Provider-native expansion | BLOCKED_OFFLINE: provider-side behaviour cannot be exercised by a fake |
| C | One-pass unverified LLM expansion | BLOCKED_OFFLINE: needs a priced LLM route, and unverified expansion is not admitted to production |
| D | HAPE structure + deterministic verification + compiler (no LLM) | EXECUTED_FIXTURE |
| E | D + one Core-authorized, evidence-bound scoped repair through `core.pipeline` | EXECUTED_FIXTURE |

**Per-request record fields** (`benchmark.json` / `benchmark.csv`):
- arm, replicate, run, label, quality_claim, brief/plan sha;
- stage, shot, method, endpoint, actual model;
- profile/schema sha, reference hashes, seed support;
- prompt sha, prompt version, compiled fingerprint, prompt mode, native-expansion fields sent;
- request/attempt ids, cost bound (route estimate; `null` = unpriced), confirmed cost (`null` offline);
- media sha, evaluation ids, evaluator version, gate states;
- human review (`none`), decision, failure reason.

Arm E records the prompt lineage: version, parent version, prompt-text sha, Core state, whether the final candidate is the child, and the preference record.

**Reproducibility.** `stable_view()` must be equal across runs on the same plan (`test_hape_020_…`).
- Core plan, report and candidate ids are random per run.
- Repaired prompt versions bind Core's report by hash.
- For those versions the prompt-text sha and lineage shape are therefore compared instead of the version hash.

**What P0 shows (fixture-level only)**
- A and D send different prompts for identical media.
- D sends the compiled fingerprint and schema hash, and turns native expansion off on FLUX edit (`enable_prompt_expansion: false`).
- E regenerates motion only, and Core keeps the child in the scripted `improved` scenario.

## P1: real-model benchmark (NOT executed; requires separate authorization)

**Preconditions**
- Verified prices for every route, including the FLUX edit, H3 and the HAPE LLM routes.
- An authorized spend cap.
- A real Core evaluator (visual and semantic).
- A pre-registered brief set.

**Design**
- Arms A–E on the same briefs, plans and references, with ≥3 replicates per arm.
- Seeds are recorded where the endpoint supports them.
- Outcomes are separated by axis:
  - **correctness**: mandatory gate pass rate, defect counts, repair success rate, rollback rate;
  - **artistic**: blinded human review with recorded reviewers, with model predictions reported separately as advisory;
  - **cost and latency**: confirmed USD and requests per accepted candidate;
  - **marketing**: only with audience evidence, which is out of scope here.
- **Decision rule:** HAPE (D/E) is preferred over A only if correctness is non-inferior and cost is within the cap. Artistic differences are reported as a separate axis, never merged into correctness.
