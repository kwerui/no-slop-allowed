# Frozen handoff for final merge

Branch: damir/backend-integration-api. Base: integration f39fdc5.
Scope: backend/ only. Do not copy or overwrite frontend/, decompose/, rendering/, semantic/ or Core.
The other Codex owns codex/unflat-frontend and frontend/; no changes to its checkout were made.
No merge or paid calls. No additional tests/features after the user's freeze instruction.

Launch from this branch's checkout:

```powershell
python -m backend --root backend/.state/projects --settings backend/settings.example.json --port 8080
```

Main API: /api/projects, /assets, /manifest, /editor, /versions, /layers, /jobs;
/api/jobs/:id/events, /cancel, /retry; registered /media URLs support byte ranges.
Native unflat.editor/1 is preserved under editor.project. Existing Core traces are bridged through
backend/client.js:createCreator to frontend.connectCreator; no result/progress is fabricated.

Explicit flags left OFF in settings.example.json:
- allow_paid=false, budget_usd=null, approval_id=null: no live model calls.
- decomposition_callable=null and compositor_callable=null: unavailable integration is blocked,
  while generated/imported media and history remain accessible.

Optional owner integration is in settings.local-decompose.example.json. It delegates to Claude's
decompose.decompose_video(LocalDiscoverer) and decompose.export via backend.owner_adapters, with no
algorithm duplication. The owner package is not committed to this branch. Two focused tests passed
on its exact unpublished snapshot a4dd6693f45b67b887fe4ecb063fcfebc54e1f44a7eb5dd5c38d442718b38492.
Publish/install that package before enabling the optional configuration. Owner transforms use
editor.layer_edits; they do not silently substitute for the frontend's separate native project graph.

Results available at freeze: 21 Python baseline tests, 2 focused actual-owner tests, 2 Node client
tests passed. The combined full suite was not rerun after the optional binding addition. Real filmed
flower.mp4 ingest/save/trim/export passed technical QC with explicitly requested silence, no synthetic
masks and an unchanged source hash. Its decomposition was correctly blocked in that default smoke.
The extra real-media owner-decomposition smoke did not run after the stop instruction.

Critical blockers for merger:
1. Claude must publish/install decompose/; its source remains untracked in the separate owner checkout.
2. Frontend native Canvas graph still needs its side-effect-free export adapter; unsupported graph
   operations remain blocked. Canonical owner layer_edits are supported by the optional binding.
3. Live generation still needs explicit budget approval and existing Core/provider dependencies.
4. Final acceptance belongs to Core, not backend technical QC. No claim of validated semantic identity.

API.md is the exact route/adapter contract. VERIFICATION.json records completed checks.
