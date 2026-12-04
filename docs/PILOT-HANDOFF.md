# Pilot handoff, 2026-12-04

**Verdict: see the Verdict section** (NO-GO unattended; conditional supervised pilot).

## Checkpoint
- Branch: `refs/heads/damir/unflat-hape-integration`
- Previous verified code SHA: `ad9f183c8980a131d6df0703c3da80fc2588542f`; this session's commit is recorded in the git log after `cbe1250`.
- Tests: full suite 1026 passed, 2 skipped, 0 failed (`logs/bug44-59_full_pytest.txt`).
- Base reproductions: `logs/bug15-21_base_9a00185_reproduction.txt`, `logs/bug22-28_base_9a00185_reproduction.txt`.
- Paid requests: none. Nothing merged into main.

## Completed: BUG-01..28 (all FIXED, with regressions)
- **01–08:** planner merge and contract, exposure admission, scoped repair, route compatibility, provider latency,
  torn journal tail, reconcile wait. See `docs/planner-failure-root-causes.md`.
- **09–14:** single-flight calls and uploads; resume quotes only the remaining work; replay-only planner recovery;
  reconcile before admission; critique isolation (real path: a malformed rewrite `assessment`); write-once plan
  checkpoint.
- **15–21:** strict OCR envelopes; shot-scoped unexpected text, numbers included; export hash verified before
  publish; Vision coverage cannot be replaced by OCR; NOT_APPLICABLE needs verified coverage; Core validates
  report bindings; clip evidence bound to plan, references and evaluator.
- **22–28:** distinct expansion revisions; prompt-version lifecycle; polarity and contradiction checks (also fixed
  a committed backspace byte that disabled the render-cue regex); strict LLM envelopes; transfer bytes
  hash-verified; HAPE deterministic preflight; usable-interval verdict in clip acceptance and bounded repair.

## BUG-44..59 (this session; baseline `cbe1250`)
Evidence: `logs/bug44-59_base_cbe1250_reproduction.txt` (12 defect tests fail on base, 6 controls pass) and
`logs/bug44-59_full_pytest.txt`. Regressions: `tests/test_pilot_evidence.py`, `tests/test_gateway_single_flight.py`.

| Finding | Classification | Result |
|---|---|---|
| BUG-44 journal persistence | Reproduced defect | FIXED. A paid journal OSError sets `journal_failure`, writes an emergency `<journal>.emergency` copy, keeps the record in memory and refuses every new paid submission ("FINANCIAL PERSISTENCE FAILURE"). Durable recovery is not guaranteed if storage is fully unavailable. |
| BUG-46 ambiguous submit | Reproduced defect | FIXED. An unclassified submit exception is `ProviderOutcomeUnknown`, so the same logical ID is not resubmitted (1 remote submission). An HTTP 4xx rejection stays a definite failure. |
| BUG-57 stale frame | Reproduced defect | FIXED. The old file is removed before extraction; ffmpeg must return 0 and produce non-empty output. |
| BUG-58 missing tracks read as still | Reproduced defect | FIXED. `changed_pairs`/`measured_pairs` coverage: with under 50% measured, "no subject motion" FAIL becomes NOT_VERIFIED and a static-camera PASS becomes NOT_VERIFIED. Frozen-frame detection is unchanged. |
| BUG-54 end state | Reproduced defect | FIXED (partial scope). `end_state:<shot>` (action family, so it repairs into motion) is asked in the existing frame-inspection request. Limitation: frames are sampled over the whole generated clip, not only the delivered trim; `end_state` is not yet in the expected-check inventory. |
| BUG-56 repair weakens intent | Reproduced defect | FIXED. `verify_preservation` refuses changes to action, end_state, motion_requirement, reference_ids or identity_ids unless it is a full-cut creative revision; camera/description rewording stays allowed. Reachability through every repair caller was not audited. |
| BUG-59 keyframe art direction | Quality limitation | FIXED (minimal). `composition:art_direction@<shot>` from `plan.style` + `shot.background` rides on the same image request and maps to keyframe repair. Only what the plan states is asked. |
| BUG-49 commercial vs technical | Quality limitation | PARTIAL. `Decision.commercial_status` is `not_assessed` / `weak_artistic_evidence` / `pending_human_approval` and is never "approved"; technical acceptance rules are unchanged. Commercial approval is a human decision. |
| BUG-51 essential brief requirements | Architectural limitation | DEFERRED. Q can still accept low brief coverage when mandatory checks pass. Pilot: human review of brief fidelity is required. |
| BUG-52 craft findings to repair | Architectural limitation | DEFERRED. Craft findings remain advisory. |
| BUG-45, 47, 48, 50, 53, 55 | Deferred | Not started. The BUG-29..43 backlog is unchanged and still counts toward readiness. |

## Verdict
**NO-GO for unattended production. CONDITIONAL GO for a controlled, operator-supervised offline-to-live pilot
only if** the restrictions below hold and a human approves the brief fidelity (BUG-51) and the commercial quality
(BUG-49) of the final cut before any publication. The integrated offline rehearsal was **not executed** in this
session.

## Pilot restrictions (apply when GO)
- One process, one run, `--authorize-paid` with finite `max_total_usd` and `max_requests`.
- Hard cuts only. Approved, hash-locked soundtrack only. Immutable, hash-verified references.
- Bounded retries: at most one local HAPE repair per stage (`retry_same_stage` only where the plan grants it).
- No resume across code changes. If any request is left unresolved after reconciliation, stop.
- Disable deferred or unsafe paths: no full-cut revision rounds beyond one, no custom paid evaluators, no
  unpriced routes.

## Next executable steps
1. Run one offline rehearsal (not done in this session):
   `python -m creative.experiments.hape_offline_e2e` (fake transport, $0).
2. Implement BUG-51 (essential brief requirements as FAIL / NOT_VERIFIED checks) and BUG-52 (corroborated
   craft findings into `RepairTarget`), add `end_state` to the inventory, then re-evaluate GO.
