# CR-014 contextual claim candidate

Base 23011d14797c517a3e757bf6584965471abd7dda, based on Agent B checkpoint 414c0e4.

Adds conservative deterministic quantity evidence: explicit advertised entity, relation, literal/unit, approved source ID, source hash and character range. Unsupported or conflicting quantitative assertions are rejected, including when a different product supplies an identical number. Narrow primary-brief descriptive forms preserve the existing event/brand examples.

Scope: CR-014 PARTIAL pending full production regression and broader entailment. This is not general natural-language entailment or source truth verification. Unrecognized quantitative forms can be rejected conservatively; other commercial claims still use existing validation. Explicit bare amounts retain legacy display compatibility only with bound facts or required primary-brief copy.

Verification: 12 isolated helper tests passed locally (Python pytest). Helper git blob: a37ec798a0e2b596f33e44c7e18f2cdfe1fb2cb4. Local test file imported helper directly, published tests import through creative. Full checkout unavailable because GitHub DNS resolution failed. No full-suite or production integration success claim.

Run on a complete checkout:
    python -m pytest tests/test_claim_context.py tests/test_creative_planning.py tests/test_creative_production.py tests/test_creative_io.py tests/test_recovery_media_deadlines.py -q

Do not merge or mark VERIFIED until baseline compatibility and all acceptance criteria are confirmed. No paid requests or uploads.
