# ChatGPT recovery assist — CR-003 / CR-008 candidate

Base: `414c0e448fca3a76d2db776378ec4f2a23f2c768` (Agent B production checkpoint). No HAPE or agent branch changes.

## Implementation
- CR-008: move media stat and tool resolution into the shared bounded worker; use one inspection child deadline for probe, full decode and hash; resolve/allowlist local fixture paths inside the worker.
- CR-003: propagate the admitted operation child deadline into synchronous evaluation; use Core's existing capped worker and residual tracking, no new executor.
- Existing process interface retains its positional timeout; optional explicit deadline is additive. Local result allowlist, streaming fetch, atomic publication and redaction remain in place.

## Verification status
Candidate implementation only; neither full nor targeted pytest executed on the actual checkout in this environment. Direct Git checkout is unavailable (DNS). Tests are supplied, not represented as passed. Run:
```
python -m pytest tests/test_recovery_media_deadlines.py tests/test_creative_io.py tests/test_creative_production.py tests/test_execution.py tests/test_execution_r2.py -q
```
The media stat regression requires FFmpeg/FFprobe installed (existing renderer dependency). Review integration with Agent A's unpublished HAPE branch; do not overwrite agent work. CR-003/008 remain PARTIAL pending execution, cancellation/cleanup evidence and broader production-path review. Python threads cannot be forcibly stopped; residual work stays tracked. No claim of immediate subprocess cancellation. CR-014 remains separate and unresolved.

No paid inference, transfers, main merge or force-push.
