# Bounded approved research

The admitted asynchronous planner consumes `approved_source_catalog` from the
existing `SLON_CREATIVE_CONFIG` / Backend `creative_config` channel. Entries have
stable `id`, `identities` (explicit product/brand scope), `approval: "approved"`,
`provenance`, and either approved inline `text` plus normalized `sha256`, or a
`url`, explicit `allowed_hosts` and approved raw snapshot `sha256`.

Discovery matches scoped entities against the brief, prefers an exact title match
and resolves ties by stable source ID. It scans at most 64 catalog entries and
selects at most three sources, including explicitly supplied sources which take
priority. The shared stage deadline caps discovery/collection together at 12 seconds;
each remote read retains the existing HTTPS allowlist, no redirects, 200 KB and
10-second bounds. No paid search, model web tools, uploads or source approval from
credentials is introduced. No web request is made by the regression fixtures.

Normalized source text, original snapshot hash, text hash and provenance bind the
grounded facts. URL user information/query/fragment are removed from persisted
provenance; an opaque URL hash retains exact input identity. The private local
configuration retains any original URL needed for retrieval. Research state,
selected versus verified IDs and unavailable-source reasons are recorded separately,
including when model planning falls back. A selected URL is not proof it was fetched.

This restores autonomous discovery **within an operator-approved catalog**. It
does not supply general web discovery or infer new website/brand permission. Unknown
products or unavailable approved snapshots stay `NOT_VERIFIED`; no human input is
required to fabricate a substitute. Reference-image rights and exact identity remain
separate prerequisites. Literal source grounding is not contextual entity/relation
entailment or a guarantee that source claims are true. AG-008/CR-028 remain PARTIAL
for broader approved-domain discovery; CR-014 remains PARTIAL for contextual claims.
