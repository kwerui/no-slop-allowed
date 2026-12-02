# Agent A — W8 final checkpoint report (Master Recovery Plan, Section 11)

## Header

| Field | Value |
|---|---|
| Package / owner | W5 G1–G5 (A side), W6 publication, W8 reconciliation and integration. Agent A. |
| Baseline SHA | Audit baseline `3552ecf`. W0 start `ac69a8f`. |
| Integrated dependency SHA | Agent B `ca676d6` (`codex/unflat-v2-production`). It changes no A-owned file. |
| Not integrated | B has since pushed `a4f2367` and `bb3f7d5`, which touch only B-owned files. They are **not** in `fa40cfc` and have not been verified in combination. |
| Final pushed SHAs | A branch `codex/unflat-v2-intelligence` = `8054ec1` (code) + this report. Integration branch `codex/unflat-v2-integration` = `fa40cfc` (A `8054ec1` + B `ca676d6`). Nothing is merged into `main`. |
| Result | **PARTIAL.** The combined suite on `fa40cfc` passed (720 passed, 0 failed). 132 of 135 A IDs are VERIFIED. 3 are BLOCKED with evidence (listed below). Release-ready is not met (Section 12 below). |

## Combined suite on the immutable SHA

The run used a clean detached worktree at exactly `fa40cfc8af9c8de5c9d6ff5e8be8ca229ab12138`, with modules
imported from that worktree. The raw logs are `docs/recovery/logs/fa40cfc_pytest.txt` (pytest) and `docs/recovery/logs/fa40cfc_run.txt` (SHA, import paths, Python version, collection count, node output).

| Suite | Passed | Failed | Skipped | Deselected |
|---|---:|---:|---:|---:|
| `pytest tests rendering/tests backend/tests` (725 collected) | **720** | **0** | 5 | 0 |
| `node --test backend/tests/client.test.mjs` | 9 | 0 | 0 | 0 |

**Skips:**
- `test_textcheck.py:49` (twice): GX10 is not reachable, and live fal OCR is opt-in.
- `backend/tests/test_owner_decompose.py` (twice): the owner decompose package is not installed.
- `backend/tests/test_w6_backend.py:502`: symbolic links need privileges on this host.

All skips are environmental or opt-in. None hides an assertion.

### Earlier A checkpoints

| SHA | Result |
|---|---|
| `91f54db` | 604 passed, 0 failed |
| `3f3d250` | 619 passed, 1 failed (A-NEW-009 clock; fixed in `f4d7dd1`) |
| `e52d5dc` (clean offline venv) | 621 passed, 1 failed (A-NEW-009), 5 skipped |
| `600d556` | **622 passed, 0 failed, 5 skipped**; node 2/2 |
| `612bcdb` (A `600d556` + B `8225913`) | **699 passed, 0 failed, 5 skipped**; node 9/0 |
| `fa40cfc` (A `8054ec1` + B `ca676d6`) | **720 passed, 0 failed, 5 skipped** in 677 s; node 9/0 |

## Commands and environment

| Item | Value |
|---|---|
| OS | Windows 11 Pro 10.0.26200 |
| Python | CPython 3.11.15 (`.venv`, installed with `uv`) |
| FFmpeg | 9.1 (gyan.dev full build) |
| Node | 24.18.0 |
| Lockfile | `backend/requirements-lock.txt` (BE-045). A clean install reproduces offline with `uv venv --offline --python 3.11` and `uv pip install --offline -r backend/requirements-lock.txt`. |
| Temp directories | `TMP`/`TEMP`/`TMPDIR` = `K:/no-slop-wt/.tmp`. Test environment: `SLON_*` is cleared by the conftests (A-NEW-010). |
| Suite command | `python -m pytest -q -p no:cacheprovider -rfs tests rendering/tests backend/tests` |
| Node command | `node --test backend/tests/client.test.mjs` |

## Defect IDs (135 assigned to A)

The per-ID table is the one generated in `AGENT_A_RECOVERY.md` (`agent_a_ledger.py` reading
`agent_a_status.json`). Each entry gives the reproduction, implementation, regression test path, commit and
limitation.

| Status | Count | IDs |
|---|---:|---|
| VERIFIED | 132 | AG-001–004; CORE-001–037; SEM-001–025; TXT-001–006; VIS-001–012, VIS-014–021; BE-001–029, BE-031–039, BE-044–045 |
| BLOCKED | 3 | BE-030, SEM-026, VIS-013 |

### Remaining IDs: reason, affected path and next action

| ID | Reason | Affected path | Workaround / next action |
|---|---|---|---|
| BE-030 | A Backend export of `unflat.editor/1` must bind to B's canonical browser compositor, not duplicate it. B confirmed that the `rendering.editor_adapter.compose` interface is not implemented yet. | `backend/` export route; B's `frontend/scripts/editor_server.py` | B publishes a server-side compositor entry point, or binds the frame-upload export to a saved backend version (SHARED_CONTRACTS §14). Then A binds and tests it. |
| SEM-026 | A real-media quality report needs authorized real fixtures (motion, occlusion, lighting, edges). None exist, and acquiring them is outside authorization. The synthetic demo now declares `evidence_class=synthetic_unit` and `real_world_quality_evidence=false`. | `semantic/demo.py`, `outputs/semantic-demo/` | The user authorizes and supplies real fixtures. |
| VIS-013 | Calibrated confidence needs a labelled dataset with a held-out split and FP/FN rates. None exists. Every confidence is labelled `heuristic_uncalibrated`. | `vision/schemas.py`, `vision/engine.py` | Build a labelled dataset. Until then, confidences are orderings, not probabilities. |

## W5 gates G1–G5 (A side): evidence

| Gate | Evidence (all offline; regression tests in the combined suite) |
|---|---|
| G1 spend and execution safety | `tests/test_execution_r2.py`: paid authorization, spending limits, concurrent admission, an unknown request is never resubmitted, ambiguous polling, uploads need authorization, the CLI refuses unbounded spend. Also: `test_request_cap_blocks_n_plus_one_including_uploads`, gateway timeout/cancel and redaction tests. B: `test_invalid_or_unverified_paid_route_is_refused`, `test_stale_h3_price_cannot_authorize_production`. |
| G2 media integrity | Alias, oversize, BoundedWriter, corrupt media, audio remux and aspect tests. VFR (A-NEW-012): `test_vfr_samples_carry_each_frames_true_timestamp`, `test_vfr_source_is_refused_not_silently_retimed`, `test_vfr_contact_sheet_samples_use_true_frame_times`. |
| G3 evaluation and acceptance | `tests/test_quality_gates.py`, `tests/test_evaluation_contract.py`, `tests/test_w2_evaluation.py`. Acceptance requires a completed mandatory evaluation. Nothing is auto-accepted on technical QC. |
| G4 targeted repair | `test_unbound_masks_are_rejected_by_core_repair`, `test_tampered_mask_asset_is_rejected`, `test_bound_masks_repair_succeeds`, `test_binding_must_match_mask_shape`, `test_geometric_child_invalidates_masks`, `test_grade_child_keeps_lineage_and_masks`, `test_cr_025_renderer_audio_repair_preserves_coded_video_and_rejects_visual_change`, `test_wrong_currency_routes_to_overlay_rerender_for_that_shot_only`, `test_overlay_repair_does_not_generate_media`, `test_derive_child_flags_no_op_and_refuses_aliasing`, `test_failed_repair_is_bounded_and_retains_parent_without_broad_rerender`, `test_drifted_element_is_regenerated_not_locked_by_semantic_repair`, `test_empty_protected_mask_never_certifies`. B's real local overlay repair: `test_w4_real_overlay_child_preserves_source_and_audio_bytes` (evidence `W2_LOCAL_REPAIR.json`, `REAL_LOCAL_RENDER_NO_GENERATION`). |
| G5 offline pilot | `test_offline_pilot_runs_fake_gateway_and_real_local_renderer`, aspect tests, creative planning concept tests. See the next section. |

## Offline, real local media and live evidence (kept separate)

| Class | What exists |
|---|---|
| Offline (mocks) | The full suite. `FakeTransport.paid=False` is used only on genuinely offline fakes. |
| Real local media (no generation) | **W5 offline pilot**: fake gateway plus the real local renderer, 0 real requests. Both cuts have sha256 `da8e72c3…`, identical to B's evidence: 336 frames, 14 s, 640x360. Technical QC passed. `final_acceptance = NOT_EVALUATED_NOT_ACCEPTED`. B's `W2_LOCAL_REPAIR.json` is real local re-rendering. |
| Authorized live evidence | **None.** No paid inference, reference upload or GX10 transfer was authorized or run. The W5 dry run reports `DRY_RUN_NO_PROVIDER_CALLS` and live BLOCKED. The flower experiment (Section 9) was not run, because it needs paid generation. |

**W5 dry run, as planned:**
- 6 generation requests; at most 30 provider requests.
- 6 inline reference transfers, each needing approval.
- `verified_total_cost_bound_usd = None`: only Kling has a verified estimate ($0.35), so the run cannot be authorized under the bounded-spend rules.

## Spend

| Item | Value |
|---|---|
| Actual known spend | **$0, zero paid requests** |
| Reserved | $0 |
| Unresolved exposure | $0 |

Historical traces under `outputs/` record $0.071, $0.062 and $0.071 from 2026-11-28. Those predate this
recovery and are preserved unchanged (`SECTION7_AUDIT.md`).

## Contract changes for Agent B

`SHARED_CONTRACTS.md` §15 (W8), at A `8054ec1`:
- `HierarchicalConfidence.calibration`
- `CinematographyIntent.framing_intent`
- VisualReport `intent_by_shot` and `sampling_coverage`
- `MediaInfo.sampling`
- the `parallax_or_independent_rigid_motion` violation type (status `ambiguous_or_stylised`, excluded from hard verdicts)
- `Preservation.scope` / `exact_pixels_kept`
- vision CLI `--gate` exit codes 3/4
- `semantic.apply.VariableFrameRateSource`

All of these are additive and backward compatible. The earlier §11–§14 still apply.

## Section 7 audit

See `SECTION7_AUDIT.md`. It covers 16 test files, 14 technical files (fixtures, traces, demo metrics,
`pyproject.toml`) and the clean offline install. Historical outputs and traces were validated read-only. None
was rewritten. Legacy plans are labelled `is_legacy`, and aborted runs keep their original notes.

## Known limitations and new findings

| ID | Finding | Status |
|---|---|---|
| A-NEW-009 | Virtual-clock test: 8–70 ms real scheduling jitter under host load can exceed the 25 ms real slack. The clock quantization was fixed, and no bound was changed. | LIMITATION |
| A-NEW-010 | Non-hermetic `SLON_*` environment. | fixed |
| A-NEW-011 | No rejection rule for a payload from a newer, incompatible `schema_version`/`contract_version`. | LIMITATION; needs A/B coordination |
| A-NEW-012 | VFR timing. | fixed. Residual: the legacy `semantic.video_io.composite_video` and `tracking_manifest` assume a constant rate. |

**General limitations:**
- Vision and semantic thresholds are heuristic and uncalibrated (VIS-013).
- No real-media semantic quality evidence exists (SEM-026).
- The lockfile is verified only for Windows / CPython 3.11.

## Coordination requests from B (outside A's 135 IDs, not acted on)

- BE-042 and BE-043 (B's range).
- AG-006.
- A policy fingerprint in the evidence chain.

These are recorded for the next planning round. A has not expanded scope into them.

## Section 12 Definition of done (assessment)

| Level | Status |
|---|---|
| Pilot-ready | **Met for the A scope.** The offline deterministic production passes, nothing calls a real provider by default, the dry run is executable, and the authorization requirements are verified. |
| Repair-ready | **Met for the A scope.** Repair evidence is target-specific with lineage, protection and bounded failure, and there is no silent broad fallback (G4). |
| Product-ready | **Not met.** BE-030 export is blocked on B, and B's frontend items are open. |
| Release-ready | **Not met.** The combined suite is verified on `fa40cfc`. Still missing: no authorized live experiment exists, B has open IDs (66 of 110 OPEN at B `8225913`), BE-030/SEM-026/VIS-013 are blocked, and the user has not approved a merge into `main`. |

## Next merge gate and prerequisites

1. The user reviews `codex/unflat-v2-integration` and explicitly approves (or declines) the merge into `main`.
2. Agent B closes or defers its open IDs and provides the BE-030 compositor entry point.
3. Optionally, the user authorizes a bounded live experiment. That needs verified prices for every route, because `verified_total_cost_bound_usd` must not be None.
