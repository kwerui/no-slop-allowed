# Shot-specific routing and admission

The paid production path consumes A1 `5595466ddeeb8538657427a441118553278169dd`
(`core.admission`, SHARED_CONTRACTS section 16). One existing Gateway still owns
authorization, deadlines, submissions, cancellation and spending. This does not
introduce a scheduler or a model ranking.

`creative.route_selection.select(plan, deadline)` reads at most 32 approved local
qualification records through `SLON_CREATIVE_CONFIG.route_qualifications`. Each
catalog entry needs `path`, exact `sha256`, `approval: approved`, and `provenance`.
Configuration bytes are bound with A's `admit_creative_config` / `verify_admitted`.
Relative qualification paths bind to the configuration directory. Each record is
bounded to 128 KiB and checked before and after reading.

Records declare `state: VERIFIED`, `qualification_method`, exact `endpoint`,
`stage`, `arguments`, `evidence_url`, `reference_field`, `max_references`, supported
production `modalities`, `aspect_ratios`, and a positive finite `max_latency_s`.
Motion additionally needs exact qualified `actions`, `camera_moves`, a finite
`max_duration_s`, and `identity_conditioning_qualified` for identity-bound shots.
The qualification must concern the actual route/configuration and required
action; accepting a prompt field in an API schema does not establish it. The
planner's capability ID cannot replace this approved source. Qualification
accuracy remains the responsibility of its approved evidence; no real model has
been qualified by the synthetic tests.

The named `pricing_key` must resolve to A-admitted `pricing` with the same
endpoint, `unit: request_upper_bound`, `basis: conservative_request_upper_bound`,
and `arguments_sha256` computed by `creative.media.fingerprint(arguments)`.
`usd` is the documented worst-case amount for **one request with this exact
configuration**, not an unsupported per-second or token rate. Keep unknown prices
unknown. No real price records are supplied by this checkpoint.

Selection excludes incompatible actions, references, formats and time bounds,
then sorts by approved upper cost, latency and endpoint. For a keyframe→motion
chain, each stage must fit half the remaining stage deadline; this conservative
rule may reject an uneven chain and does not promise provider completion. A's
deadline remains enforcing. Actual inputs for every paid stage are checked
against the existing recorded public API schemas before any generation request.
Explicit route arguments are subject to the same qualification check.

`validate_paid_routes` uses A's `exposure_bound` for the prospective generation
requests and records the asset evaluation graph as **unknown**. A1 does not
publish the analyzer request topology/maximum for each asset. Consequently paid
production remains blocked before submission even when synthetic route data is
complete. Do not replace this unknown with a guessed evaluator cost, omit
evaluation, upload references, or use a default spending allowance. The existing
offline pilot still uses explicit fake providers and real local rendering.

Evaluation cache intent now includes A's authoritative
`mandatory_inventory(plan).inventory_fingerprint`, in addition to the exact plan,
shot, evaluator version, media/reference hashes and consumed checkpoint. A policy,
checker, analyzer model or threshold change invalidates the decision. This does
not make an uncalibrated perception result an empirical guarantee.

Tests use synthetic qualification/pricing records solely to establish rejection,
selection and binding behavior. No paid calls or external transfers are tests.
