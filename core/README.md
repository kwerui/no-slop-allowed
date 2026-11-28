# core/ and agent/ — contracts and loop

Owner: Nikolay. Schemas: [`schemas.py`](schemas.py). Sample payloads: [`../fixtures/`](../fixtures/).

## Run

```bash
python -m venv .venv && .venv/bin/pip install -e .[dev]
export FAL_KEY=...                       # planner LLM; without it a template plan is used
python -m agent run briefs/02-nike.md briefs/04-granola.md --budget-min 15
# -> outputs/<brief>/final.mp4 + outputs/<brief>/traces.json
pytest
```

`--stub creative,vision,semantic` forces a module to the stub. A module that isn't written yet is
stubbed automatically; `traces.json` → `modules` says which ones were real.

## Loop

```
brief ─► agent.plan ─► creative.render ─► vision.measure  ┐
                           ▲              semantic.measure ┘ (parallel)
                           │                    │
                           └── revise ◄── core.decide ──► accept ─► package
                                              └► reject / out of time ─► best candidate (rollback)
```

- **Only core decides.** Measurements return scores and evidence, never verdicts.
- **Score:** hard gates (no vision `fail`, no semantic element `lost`; brief coverage ≥ X is off until
  semantic measures it from the video), then
  a weighted geometric mean: visual 0.35, brief coverage 0.25, preservation 0.25 (the weakest
  element counts), engagement 0.15. Accept at Q ≥ 0.72. All thresholds are in `policy.py`.
- **Revise:** at most 3 rounds, stop after 2 rounds without +0.02 gain, and only if the time left
  covers the slowest round so far plus 30 s for packaging.
- **Routing:** a small visual issue that vision proposed a fix for goes to `vision.apply`; everything
  else goes back to `creative.render` with `feedback.instructions` and `feedback.targets`.
- **Rollback:** if nothing is accepted, the final video is the best measured candidate, not the latest one.
- **Never dies on a module error:** a crashing evaluator counts as "not measured" (neutral 0.6, and
  it always loses the rollback ranking); a failed revision keeps the best so far.

## What each owner implements

Functions may be sync or async. Core calls them with keyword arguments only. Accept `**kw`.

| Owner | Package | Function | Returns |
|---|---|---|---|
| Damir | `creative/` | `render(*, plan, brief, feedback=None, parent=None, workdir, **kw)` | `Candidate` (`parent_id`=`parent.candidate_id`, `round`=`parent.round+1`) |
| Kirill | `vision/` | `measure(*, candidate, plan, workdir, parent=None, **kw)` | `VisualReport` |
| Kirill | `vision/` | `apply(*, candidate, report, action, plan, workdir, **kw)` (optional) | new `Candidate` |
| Kristina | `semantic/` | `measure(*, candidate, plan, brief, workdir, parent=None, **kw)` | `SemanticReport` |

Rules:
- Every report carries the `candidate_id` it measured; a mismatch is ignored and logged.
- Assets are paths or URLs. Never overwrite: an edit is a new `Candidate` with `parent_id`.
- Put each external call (fal, LLM, ffmpeg) in `tool_calls` with arguments, result, duration and
  cost: it goes straight into `traces.json` for the judges.
- `plan.must_keep` lists what semantic/ must check is preserved (product, logo...).
- Scores are 0..1. In vision, use `severity="fail"` only for something that must block acceptance.
