# Agent B recovery ledger

W0 tested SHA: `ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945`. Audit baseline: `3552ecf07482c005023dcf236c9ef03e1234c012`.
Master source SHA256: `3e71cd44dc70f8a99f70488f63351b8750c66b3cd58e8eb20404cdcfbb5b16d8`. Entire source read before changes.
All 110 assigned observations are retained. The [JSON ledger](AGENT_B_RECOVERY.json) stores every required field for each ID.
OPEN entries remain audit hypotheses. An unverified current line or unimplemented commit is null, not an invented anchor. No paid inference, uploads or live GX10 transfer has been executed.

Status totals: BLOCKED=4, DEFERRED=2, PARTIAL=38, VERIFIED=66.

## Checkpoints

### W0 baseline verification

Tested source SHA: `ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945`. Result: **PASS**.
- Python 3.11.15; Node 24.18.0; npm 11.16.0; installed only declared local test/runtime dependencies.
- Existing Creative + complete Rendering suite: 175 passed in 111.02s, 0 failed, 0 skipped.
- Frontend unit tests: 19 passed; JS BackendClient tests: 2 passed; baseline browser tests: 10 passed in 37.2s.
- Browser tests used the legacy loopback editor and local fixtures, not a complete production Backend path. FE-045/046/058 remain open.
- Historical 16 fake classification failures are not reproduced at this newer baseline: FakeTransport.paid=False is already committed at ac69a8f.
- C: had about 46MB free. Supported runtime, detached verification checkout and temporary media use the writable K: workspace; no existing user files deleted.
- Master Plan read entirely before changes; all 110 assigned IDs recorded; no provider calls, external reference uploads or live GX10 transfers.

### Independent renderer integrity checkpoint

Tested source SHA: `7a60f8537ae9a8ae8ff5dc120844d6c1e4629082`. Result: **PASS**.
- Pre-fix: 9 failures reproduced across REN-NEW-002/003/004/010/011/012.
- Post-fix: 37 focused unit checks passed; 22 real-media and production-format checks passed.
- Full owned Creative + Rendering suite: 189 passed in 103.52s, 0 failed, 0 skipped.
- Actual short-video/long-audio fixture cannot authorize padding; source hash preserved.
- Actual fractional edit: 36 frames, 1.5s; actual landscape/portrait/square defaults: 144 frames, 6s each.
- W1 execution/evidence, W4 immutable child and W6 Backend API publication remain dependencies. Independent planner and frontend fixes continue.

### W1 integration, grounded critic and immutable frontend imports

Tested source SHA: `bbfb5d27111c612f1c0da0c34d6737cdf7987c87`. Result: **102 Python + 26 Node passed; 10 browser passed at f60a0e7**.
- Consumed exact Agent A W1 checkpoint 7d9ea67d050d36d582da4811130a0164e75f8b0f with a clean merge.
- All provider outputs and evaluator results in these production regressions are explicit mocks, not measured model capability.
- Backend W6 and strict evaluation/action W2 checkpoints remain outstanding dependencies.
- W1 deliberately blocks paid requests without a verified cost bound; planner pricing and FLUX edit bounds remain unavailable. No authorization is implied by this checkpoint.
- Handoff published on this branch; no direct Agent A chat transport available in this session.

### W1 production I/O integration and W2 merge

Tested source SHA: `c09da776f7e5a9aa81fa2bcbf82ad704051ffb90`. Result: **211 owned tests passed; merged W2: 176 focused tests passed**.
- Shared W2 implementation 33aba18 with published contract documentation 39bfb7517daa902a77f9364ab2ac1aaeaa08dc0b merged cleanly.
- Python 3.11.15; test media on K task verification root; no paid inference/uploads/GX10.
- W2 integration command: pytest tests/test_creative_planning.py tests/test_creative_production.py tests/test_creative_io.py tests/test_w2_evaluation.py tests/test_w2b_inventory.py -q; 176 passed in 11.57s.
- Remaining B adaptations: explicit audio intent/permitted text, preserve keyframe reports, full requirement cache binding and W1 child-candidate factory.
- Core W2 does not establish complete temporal action ranges; B must not treat a sampled time_s as proof a trim preserves the complete action.

### W2 production intent and immutable localized repair

Tested source SHA: `9bb293e8730af5c718a2de1e3d63c2e164fc5218`. Result: **237 passed in 35.15s**.
- Exact W2 checkpoint consumed: 39bfb7517daa902a77f9364ab2ac1aaeaa08dc0b (implementation 33aba18).
- New typed fields: Shot.audio_intent and permitted_text; all required supplied facts remain overlay-bound.
- Both keyframe and clip reports are preserved by report_id with exact source hashes; existing evaluator inventory remains Agent A-owned.
- Actual local repair proof: docs/recovery/agent_b_evidence/W2_LOCAL_REPAIR.json.
- Parent cut sha256 5f08149e250289b68c243e7e72a54e81f867f25e56951c547da9a4c37aefa628; child c825f1081aa6f3e50458f1140d4cc9fb1d763286abb23c932cd90f35dc106ce7.
- Extracted and visually inspected child overlay frame at 3.5s: exact revised copy rendered. No listening or independent creative-quality judgement claimed.
- Handoff dependency: real action-range evidence and forthcoming Backend API W6. No direct chat transport to Agent A is available; checkpoint handoff is published here.

### Bounded client wait and observable cancellation

Tested source SHA: `1149cd480e2ea74400de9eb1e60c69ef40ded323`. Result: **33 Node tests passed**.
- node --test backend/tests/client.test.mjs frontend/tests/contracts.test.mjs frontend/tests/editor-state.test.mjs
- All network responses in tests are explicit fake fetch responses; no backend or provider contacted.
- Local polling timeout does not cancel a remote job. User cancellation performs a separate bounded request and preserves failure or acknowledgement without claiming provider termination.
- BE-042/043 remain open pending exact Backend W6 manifest/idempotency/streaming contract.

### Source-bound mask and asynchronous preview recovery

Tested source SHA: `adac972e52e511a492fdf34f3d624ebd801c8e7e`. Result: **40 Node tests + 10 browser tests passed**.
- Node regressions use deterministic image/canvas doubles; browser tests decode actual local video, masks and exports.
- Existing browser suite: 10 passed in 34.7s using isolated K verification worktree and local Edge.
- Legacy browser-server contour remains FE-045/046/058; this result does not establish complete production Backend integration.
- Registered new scene regressions in npm test.

### Diagnostic fallback cannot pass as finished creative production

Tested source SHA: `2e3349ffd7327e2c9b5f1f2d77cb86dfa05a611e`. Result: **115 offline tests passed**.
- Existing Core mandatory provenance gate rejects the declared diagnostic degradation; no policy thresholds changed.
- A legitimate intentionally static concept built through ordinary to_plan is not marked diagnostic merely for being still or graphical.
- Unpriced production planning remains blocked with an explicit retained reason; no spending occurred.

### Renderer consumes W1 process-tree executor

Tested source SHA: `0b0a358d2503c2922996597c8ac2c13803052f14`. Result: **98 renderer/production-rendering tests passed in 131.08s**.
- Two new pre-fix tests reproduced shared process/deadline bypass.
- Renderer now consumes Core run_bounded, preserves CompletedProcess compatibility and reports unreaped work.
- pytest rendering/tests tests/test_production_rendering.py -q; actual bounded local FFmpeg encoding, decoding and audio QC included.

### W5 executable offline pilot and verified public API input schemas

Tested source SHA: `79bbcc8b18f4bca2b8af6be2c26584325e31584a`. Result: **251 tests passed in 54.53s; 12 pilot tests passed separately**.
- CLI: python -m creative.experiments.run_flower_pilot --dry-run --out <report.json>; no provider instantiated.
- Offline mode: six explicit fake submissions, two shared generated-keyframe placeholders and four motion placeholders; no real inference or external transfer.
- Both preserved cuts: 14 seconds, 336 frames, 640x360; sha256 da8e72c3019bedc50086e27ad4da672dec6a751e76ae6ff75a164b90e2c492b5. Identical hashes are expected because the same filmed fixture is returned for both routes. No comparative model score exists.
- Stable local artifacts and actual QC are recorded in docs/recovery/agent_b_evidence/W5_OFFLINE_PILOT.json. Two extracted frames at 1.5s and 8.5s were visually inspected; no listening claim.
- Public OpenAPI raw response hashes: FLUX 9a60ad1d07028484b03a6a05327137d48f6f1da5ba3f30b7f21bcb29a1b76caa; Kling d761a21e557c9989e0d50e0b8770fea74707907bed3af1986e2c97a2ea4f05ec; H3 d513415a9b05f3af280f46c08870d82f205fe7fbd38ec8201f22d22585713710.
- Proposed real total maximum remains unknown. Historical $3 is not authorization. Live prerequisites and exact complete-action evidence are recorded in the specification and README.

### Consume exact A-W4 repair checkpoint

Tested source SHA: `b900e9c52712d55a1ab7c43d03a990db855b764b`. Result: **97 production and W4 repair/semantic/vision tests passed in 18.79s**.
- Merged exact published documentation checkpoint 8739578a36418f8d412d9b07ec82d0235e1a8aa0, implementation a2f1642 and routing tests d092586.
- Existing B repairs already use derive_child; no competing repair factory or Core schema introduced.
- Command: pytest tests/test_creative_production.py tests/test_w4_repair.py tests/test_w4_semantic.py tests/test_w4_vision.py -q
- Next independent integration: frontend must import current checkout implementations and persist masks through serialize_layers(..., source=<exact video>).
- Backend W6 checkpoint remains unavailable.

### Preserved legacy editor completion and exact W6 consumption

Tested source SHA: `942468374d94c81c240f133b37b35a373901f381`. Result: **136 offline tests passed; 11 browser tests passed at exact 53d99b1**.
- Master Plan hash unchanged: 3e71cd44dc70f8a99f70488f63351b8750c66b3cd58e8eb20404cdcfbb5b16d8. All 110 original registry IDs remain.
- Consumed A head 91f54db, including W6 351f982 / published 7e2c9c6, CORE-003/007 action ranges babcf1d, immutable nested models beba64d.
- Initial compatibility run: 134 passed, 1 failed due to a test mutating now-immutable nested metadata. Updated the test to verify mutation rejection and separately reject an explicitly tampered copied model; no production immutability bypass.
- Final command: pytest tests/test_creative_planning.py tests/test_creative_production.py tests/test_creative_io.py frontend/tests/test_editor_server.py -q; 136 passed, 0 failed/skipped/deselected in 8.75s.
- Browser command: npm --prefix frontend run test:browser, CI=1, TEST_PORT=4187, Edge, Python 3.11.15, isolated K worktree exact 53d99b1; 11 passed, 0 failed/skipped in 33.1s.
- Native export decision and exact cross-owner interfaces are recorded in docs/recovery/AGENT_B_HANDOFF.md. Backend W6 is consumed; media authorization/idempotent project creation/schema fingerprint interfaces remain dependencies.
- No paid inference, external reference transfer or live GX10 calls. Next implementation package: scoped audio-only correction and independent W3/renderer blockers; frontend is not used as a reason to delay CLI recovery.

### W4 scoped audio repair and explicit full-cut protection

Tested source SHA: `67ec17a5af9a2c9356ee0ddcc9d51b3d3559a96c`. Result: **PARTIAL**.
- Baseline 37dc004686d8b9062ad942365b9f3de31a7f3a82; consumed A 91f54db159ddaf5d0d0c6a414040fe190800c819. Implementation 67ec17a5af9a2c9356ee0ddcc9d51b3d3559a96c.
- Changed creative/media.py, creative/production.py, rendering/{api,render,timeline}.py and README, existing production tests; evidence agent_b_evidence/W4_AUDIO_REPAIR.json.
- Python 3.11.15 isolated venv, FFmpeg/ffprobe 9.1, Windows PowerShell. Command: python -m pytest tests/test_creative_planning.py tests/test_creative_production.py tests/test_creative_io.py tests/test_production_rendering.py rendering/tests tests/test_w4_repair.py -q --basetemp=<K verification root>/pytest-audio-verify.
- Actual: 241 passed in 188.84s; failed=0, skipped=0, deselected=0. Test tree now recorded as implementation commit; prior interrupted result was not used.
- Real local 144-frame / 6s replacement and remix retained encoded video hashes; delivered loudness -15.8 and -15.9 LUFS. Parent immutable; all unrelated asset hashes preserved. Zero provider requests, uploads, spend/reserved/unresolved exposure.
- CR-025 VERIFIED; CR-026 PARTIAL. Global soundtrack scope only; mixed visual/audio repair refused. No inference, listening or artistic-quality claim.
- Next gate: approved autonomous audio source selection and remaining W3 route/price/research blockers. Native Backend export and scoped browser media authorization still require published A integration contracts.

### W3 approved autonomous audio-source selection

Tested source SHA: `c166a3f9f3eae5ba600602b164eca49c10288b02`. Result: **PARTIAL**.
- Baseline 461969171666a7867677fe3177fd537744f415b1; A dependency 91f54db159ddaf5d0d0c6a414040fe190800c819. Implementation c166a3f9f3eae5ba600602b164eca49c10288b02.
- Changed creative/audio.py, creative/production.py, creative/AUDIO_SOURCES.md and existing production/render tests. Evidence agent_b_evidence/W3_APPROVED_AUDIO.json.
- Python 3.11.15 / FFmpeg 9.1 isolated Windows verification environment. python -m pytest tests/test_creative_production.py tests/test_production_rendering.py -q: 84 passed in 42.84s, failed=0 skipped=0 deselected=0. Added short-source test: python -m pytest tests/test_creative_production.py -q -k cr_017: 8 passed, 62 deselected in 0.84s.
- Real local six-second / 144-frame render selected an authored score via relative config path and preserved its source during overlay repair; technical QC passed. Offline fixture transport only. Zero paid requests/uploads/spend/reserved/unresolved exposure.
- CR-017 VERIFIED for original approved-source-selection option. Other W3 capability/pricing/research findings stay outstanding. No listening, artistic suitability or live model-quality claim.
- The first sandbox test process stalled without result and was stopped. Established escalated offline test environment produced the recorded results; no stalled-run success is claimed.
- Next independent package: renderer text collision and explicit input color handling; CLI pilot live admission still blocked on verified route/exposure requirements.

### Rendering: measured concurrent typography collision QC

Tested source SHA: `7a016b6b1985447dd300484337ef3fcc978bd61d`. Result: **PARTIAL**.
- Baseline 8225913bcbbac6c75fe070954ce45cc690adabcb; A dependency 91f54db159ddaf5d0d0c6a414040fe190800c819. Implementation 7a016b6b1985447dd300484337ef3fcc978bd61d.
- Changed rendering/{timeline,typography,qc}.py and README plus existing renderer/production tests. agent_b_evidence/RENDER_TEXT_COLLISION.json retains exact media hashes, measured geometry and tick intervals.
- Python 3.11.15 / FFmpeg 9.1 isolated Windows environment. python -m pytest tests/test_production_rendering.py rendering/tests -q: 105 passed in 162.63s; failed=0 skipped=0 deselected=0.
- Real local collision fixture technical QC fails; deliberate overlap with two explicit reasons and sequential caption controls pass; all outputs 12 frames. No provider/evaluator fake score was used to establish layout geometry.
- REN-NEW-008 VERIFIED. Remaining color/transition/SFX/subject/probe/config observations unchanged; no global production readiness claimed. Zero paid calls/uploads/spend/reserved/unresolved exposure.
- Next integration checkpoint: reject unsupported input color profiles and preserve existing exact source timing and scoped repair behavior.

### Rendering supported SDR conversion, HDR rejection and portable batch

Tested source SHA: `0ac54b3d1ce7a2b2a8d66d0de69d80c161856065`. Result: **PARTIAL**.
- Baseline 535abbaa877a726a3f7a79e2685224ae6ffee421; A dependency 91f54db159ddaf5d0d0c6a414040fe190800c819. Implementation 0ac54b3d1ce7a2b2a8d66d0de69d80c161856065.
- Changed creative/media.py, rendering/{color,probe,assets,timeline,render,batch}.py, starter jobs, README and existing recovery tests. agent_b_evidence/RENDER_COLOR_PORTABLE.json records real hashes/metadata and blocked profile.
- Python 3.11.15 / FFmpeg 9.1 Windows venv. python -m pytest tests/test_creative_production.py tests/test_creative_io.py tests/test_creative_pilot.py tests/test_production_rendering.py rendering/tests -q: 210 passed in 207.94s, failed=0 skipped=0 deselected=0.
- An intermediate combined run had 208 passed / 1 failed because strict color policy rejected the tagged SDR 601 flower source. Added actual primaries/transfer conversion instead of bypassing policy; corrected focused run 36 passed, then clean combined 210 passed.
- Real local HDR-tag policy fixture blocked; supported SDR converted; portable batch font fixtures rendered 12 frames. Current mock-provider pilot cut hashes (not AI generation): {"h3-max": "be30c0373a2640c9f3be3874c2c948339287a3c5d71f4349d33668e32d65c864", "kling-2.5-turbo": "be30c0373a2640c9f3be3874c2c948339287a3c5d71f4349d33668e32d65c864"}.
- REN-NEW-005 and REN-NEW-013 VERIFIED. Untagged SDR assumptions, absent ICC/HDR processing and unavailable historical starter assets remain explicit. Zero paid calls/uploads/spend/reserved/unresolved exposure.
- Next package: stable content/source-bound fact IDs and approved bounded research discovery; no new architecture or research project.

### Consume published A W8 contracts without ownership changes

Tested source SHA: `7a142051a19cb296b5f2513687eba009eb586748`. Result: **PARTIAL**.
- Baseline a031c367349b176cfa86919ac5eaa4170ee6399b; clean merge 34b43ee0ea1d093043a634086e4d5b0a232172a0 of exact A 600d5561107ace439e43338ea26bc13865b4dc7c. SHARED_CONTRACTS section 15 inspected; no B edits to A-owned implementation.
- Production evaluation-intent cache now binds consumed checkpoint 600d556; rendered timeline path remains authoritative for A rendered_spans. Existing localized complete-action, immutable child and Gateway contracts retained.
- Python 3.11.15 isolated environment. python -m pytest tests/test_creative_planning.py tests/test_creative_production.py tests/test_w8_semantic.py tests/test_w8_vision.py tests/test_w4_repair.py frontend/tests/test_editor_server.py -q: 170 passed in 23.50s; failed=0 skipped=0 deselected=0.
- Synthetic media/mocks establish contract compatibility, not calibrated physical/identity confidence or live creative quality. Zero paid inference, uploads or GX10 transfers.
- B export binding decision remains rendering.editor_adapter:compose using existing server renderer (AGENT_B_HANDOFF.md); not PNG-per-frame as primary path. Implementation outstanding; branch publication does not claim A receipt.
- Next independent work: grounded stable fact IDs and approved bounded research; native editor adapter remains B implementation dependency for BE-030.

### W3 stable facts and complete source-ledger binding

Tested source SHA: `b87119c6e17152ead22ebe49364519621182abeb`. Result: **PARTIAL**.
- Baseline 50b0e34662f3233b6ca24bf4fb1e3f7c5c5433a3; consumed A 600d5561107ace439e43338ea26bc13865b4dc7c. Implementation b87119c6e17152ead22ebe49364519621182abeb.
- Changed agent/planner.py, creative/planning.py, creative/planning_examples.py, tests/test_creative_planning.py. Existing Core BriefFact schema reused; source_sha256 is optional extra provenance, not a competing schema.
- Python 3.11.15 Windows isolated venv. python -m pytest tests/test_creative_planning.py tests/test_creative_production.py -q: 130 passed in 7.16s; failed=0 skipped=0 deselected=0.
- Four deterministic failing-before cases now pass. CR-016 VERIFIED; CR-014 PARTIAL pending contextual entity/relation/unit checks. Exact $4,000 and critic preservation retained. No model or artistic-quality claim.
- Offline deterministic fixtures only; no new media produced in this package; zero provider requests/uploads/spend/reserved/unresolved exposure.
- Historical planning_event_plan.json remains unchanged; direct preflight reports old typed overlay divergence. This was not counted as a newly reproduced baseline defect or success.
- Next package: bounded approved source discovery via existing configuration channel; unavailable research stays explicitly unverified.

### W3 bounded approved research discovery and unavailable evidence

Tested source SHA: `a4f2367865f281c5b7769f8ec04ecb7c4f192adf`. Result: **PARTIAL**.
- Baseline ca676d69b1be6c74c214945df32fc8fc44b4960a; A dependency 600d5561107ace439e43338ea26bc13865b4dc7c. Implementation a4f2367865f281c5b7769f8ec04ecb7c4f192adf.
- Changed agent/planner.py, creative/{config,audio,research,planning}.py, creative/RESEARCH_SOURCES.md and existing planner/production tests. No Core/API schema or paid research service added.
- Python 3.11.15 / FFmpeg 9.1 Windows venv. python -m pytest tests/test_creative_planning.py tests/test_creative_production.py tests/test_production_rendering.py -q: 154 passed in 57.35s. After final wording/state fix: python -m pytest tests/test_creative_planning.py tests/test_creative_production.py -q: 136 passed in 6.19s. Each run failed=0 skipped=0 deselected=0.
- Offline fake planning provider only; synthetic inline catalog snapshots. Actual rendering included approved audio source selection and scoped repair regressions. No web fetch, inference or upload was executed by research tests. URL query/userinfo are absent from persisted provenance; opaque URL identity hash retained.
- AG-008/CR-028 remain PARTIAL under original broader discovery requirements. Shared child deadline and supplied-source priority tested; failed catalog content cannot be presented as verified discovery.
- Known spend/reserved/unresolved exposure zero. Next package: dependency-aware production overlap, remaining renderer audio/transition/protection and native editor integration work; verified pricing still blocks paid pilot admission.

### W3 bounded independent shot overlap and cancellation

Tested source SHA: `b0789db1a7d6b1039421f9e34f2aa0aae39f1be7`. Result: **PARTIAL**.
- Baseline bb3f7d5aa7fb05c266d816d6f5c7381195ce09b9; A dependency 600d5561107ace439e43338ea26bc13865b4dc7c. Implementation b0789db1a7d6b1039421f9e34f2aa0aae39f1be7.
- Changed creative/production.py, creative/planning.py, existing production tests and creative/PRODUCTION_CONCURRENCY.md. Control-flow evidence agent_b_evidence/W3_PARALLEL_CONTROL.json; no new Gateway/budget/scheduler.
- Python 3.11.15 / FFmpeg 9.1 Windows venv. python -m pytest tests/test_creative_production.py tests/test_execution.py tests/test_execution_r2.py -q: 130 passed in 15.54s. Final: python -m pytest tests/test_creative_production.py tests/test_creative_pilot.py tests/test_production_rendering.py -q: 110 passed in 106.46s. Each run failed=0 skipped=0 deselected=0.
- Fake provider barrier records max image in-flight=2 and video=1; per-shot approved keyframe dependency verified; sibling failure cancels and awaits pending provider work. Four cache entries survive concurrent publication; output order remains plan order.
- Real local renderer/pilot/repair tests pass through concurrent production; no generated footage or live inference. No paid requests/uploads/spend/reserved/unresolved exposure.
- CR-020 VERIFIED for original independent-shot acceptance; CR-022 remains PARTIAL for restart reconciliation. Cross-shot produced-input binding remains blocked rather than guessed.
- Next package: timed SFX/ambience through the existing renderer; remaining financial routing and native editor integration requirements remain outstanding.

### Rendering timed SFX/ambience and audio timestamp correction

Tested source SHA: `f7ac20c62f64933b470c1c769b81be8e68096124`. Result: **PARTIAL**.
- Baseline 7e9077841fd20fb70c0a01f89060eb7b5df29e76; A dependency 600d5561107ace439e43338ea26bc13865b4dc7c. Implementation f7ac20c62f64933b470c1c769b81be8e68096124.
- Changed rendering/{timeline,render,loudness}.py, README and existing command/recovery tests; creative/production.py refuses unsupported multi-track repair rather than dropping layers. Evidence agent_b_evidence/RENDER_TIMED_AUDIO.json and RENDER_AUDIO_CLOCK.json; no media committed.
- Python 3.11.15 / FFmpeg 9.1 Windows venv. python -m pytest rendering/tests tests/test_production_rendering.py tests/test_creative_production.py -q: FINAL 206 passed in 150.64s; failed=0 skipped=0 deselected=0.
- Intermediate run: 204 passed / 1 test failed because a bound assertion inspected the outer CompileError message rather than details; corrected. Targeted rerun exposed actual intermittent audio duration failure; diagnosed with bounded raw probes. Initial redundant frame-cap removal alone did not resolve invalid audio timestamps. Sample-count clock plus normalized sample bounds passed 42 targeted tests, then the final full 206.
- Real 72-frame/3s mix: effect onset/end measured in 100ms frequency-band windows, ambience retained through explicit looping, source hashes preserved, delivered loudness/technical QC passed. Three corrected raw outputs have 3s zero-based audio. No listening or artistic rating claimed.
- REN-NEW-007 VERIFIED; B-NEW-003 newly registered without renumbering original 110. Multi-track production repair remains unavailable, not silently approximated. Zero paid calls/uploads/spend/reserved/unresolved exposure.
- Next independent work: exact final frame-count gate and frontend graph validation/attribute safety while native export and remaining W3 price/route requirements continue.

### Rendering exact final frame-count gate

Tested source SHA: `718dfae10c743e99ff34fcb4aba832a7feee5668`. Result: **PARTIAL**.
- Baseline 08edf9112790cb1bb94b3b4693869062096e97ff; dependency A 600d5561107ace439e43338ea26bc13865b4dc7c. Implementation 718dfae10c743e99ff34fcb4aba832a7feee5668.
- Changed rendering/qc.py and existing recovery tests. B-NEW-004 records overly permissive technical gate; original registry IDs retained.
- Python 3.11.15 / FFmpeg 9.1 Windows venv. python -m pytest rendering/tests/test_recovery.py -q: 38 passed in 9.39s; failed=0 skipped=0 deselected=0. Before: 2 failed / 1 passed / 35 deselected in exact-frame mock cases.
- Actual fractional/frame/audio recovery renders remain valid. Synthetic metadata is explicit and not evidence of a live model or an incorrectly accepted final Core candidate. Zero provider calls/uploads/spend/reserved/unresolved exposure.
- Next frontend package tightens existing editor graph invariants, compatible asset kinds and centralized validated commits. Backend mirror remains A-owned; B will publish shared conformance fixtures and exact constraints without editing backend/editor_schema.py.

### Preserved frontend validation and conformance contract

Tested source SHA: `44256b0dc87343de7e760ce20c7e0c92462cd28e`. Result: **PARTIAL**.
- Baseline d289f409fdaa29070c1111332faaa74e0c6c6988; dependency A 600d5561107ace439e43338ea26bc13865b4dc7c. Implementations b8f6294fd7c12175c723620a6db0843092d5229c and 44256b0dc87343de7e760ce20c7e0c92462cd28e.
- Changed frontend/src/{editor-state,editor}.js, existing Node/browser tests and frontend/tests/fixtures/editor-validation-cases.json. Contract frontend/EDITOR_VALIDATION_CONTRACT.md is published for A backend/editor_schema.py mirror; no A-owned code edited.
- Node 24.18: node --test frontend/tests/editor-state.test.mjs frontend/tests/editor-scene.test.mjs frontend/tests/contracts.test.mjs backend/tests/client.test.mjs: 55 passed, failed=0 skipped=0 cancelled=0.
- Exact 44256b0 in isolated K verification worktree: npm --prefix frontend run test:browser, CI=1 TEST_PORT=4187 PYTHON=<3.11 venv> Edge executable. 13 passed in 1.0m, failed=0 skipped=0. Existing screenshots in verification worktree preserved; not committed.
- A prior final browser rerun was not executed because automatic approval review hit a usage limit. The current execution cycle successfully reviewed and ran that exact verification; no bypass or result fabrication.
- FE-016/018/032 VERIFIED at frontend boundary; FE-014/015 PARTIAL for full mask evidence and server parity. No complete product/Backend acceptance or native export claim. No paid requests/uploads.
- Next: consume exact stable integration 5ac2da81992d779d6aedd462c46f76a379640f3c; reuse CR-002/011/012 and REN-NEW-001 assistance, then B1 creative realization. Native editor compositor deferred per current cycle scope.

### Consume supplied CR-002/011/012 and REN-NEW-001 implementation

Tested source SHA: `399d07d1251e8657b2b356426ecf91e0fbbb301d`. Result: **PASS**.
- Preserved/pushed frontend checkpoint 2182ebeb763ca370c3724d4570b344b3dbc7db31 first. Merged exact stable A integration 5ac2da81992d779d6aedd462c46f76a379640f3c at 399d07d1251e8657b2b356426ecf91e0fbbb301d without conflicts or discarding newer B changes.
- Supplied source commits 1fd1e90135534d80152aeb12ed94c70ef1084ab9 and d64bb92570e02e622f828fe2fd0e9fdbfa28a088 are consumed via A cherry-picks d80105a / 7adf725. No duplicate implementation or edits to reserved CR-014/003/008.
- Python 3.11.15 / FFmpeg 9.1 Windows venv. python -m pytest tests/test_concept_selection.py tests/test_creative_planning.py tests/test_creative_production.py tests/test_plan_animatic.py rendering/tests/test_probe_cache_unit.py rendering/tests/test_probe_cache_integration.py rendering/tests/test_recovery.py -q: 203 passed in 29.99s; failed=0 skipped=0 deselected=0.
- CR-002/011/012 and REN-NEW-001 VERIFIED against original targeted acceptance with explicit limits: diagnostic animatic is not production media; originality is advisory; successful source reuse is one validation invocation; delivered QC unchanged.
- Master SHA256 unchanged 3e71cd44dc70f8a99f70488f63351b8750c66b3cd58e8eb20404cdcfbb5b16d8. No paid calls, external uploads or GX10 transfers. Full combined release suite not claimed.
- Next B1: actual art-direction realization and intent-aware adjoining-shot continuity. Published SHARED_CONTRACTS through stable 5ac2da8 contains no new verified pricing/exposure/evaluator-fingerprint interface; B2 dependent financial work must wait for exact A publication rather than invent it.

### B1 — art direction and intent-aware boundary evidence

Tested source SHA: `11ed141c2633100acfcf55985656a028ea2324dd`. Result: **229 passed, 0 failed/skipped/deselected (77.17s)**.
- Exact consumed dependency 5ac2da81992d779d6aedd462c46f76a379640f3c; no reserved CR-014/003/008 changes.
- CR-010 VERIFIED; CR-023 PARTIAL with explicit paid/empirical limitations.
- Two real 72-frame local style edits; source and output hashes in agent_b_evidence/B1_CREATIVE_REALIZATION.json.
- New A1 checkpoint 5595466 discovered after B1 tests; next dependency for B2.

### B2 — qualified routes and consumed A1 admission

Tested source SHA: `1dd88839ac23c97b4d4c69a07955e7d515d39997`. Result: **Combined 207 passed, 0 failed/skipped/deselected in 105.37s; final qualification metadata/scalar guard: 28 passed, 78 deselected in 34.72s.**.
- Exact dependency 5595466ddeeb8538657427a441118553278169dd merged at 8a2776dfe2b906128269cf4bbb4a12fa83413354; no A-owned implementation edits.
- CR-013/030 PARTIAL; CR-019 VERIFIED within default evaluator contract; AG-006/CR-006/031 remain PARTIAL, no invented bounds.
- B-NEW-005 reproduced and fixed; original 110 IDs retained.
- Existing spending/download security assertions retained against the actual _generate stage; whole-plan admission now rejects unqualified mocks earlier.
- Initial combined 205 passed/1 failed (Windows shared-source race), final combined 207 passed; final metadata guard targeted 28 passed.
- B1 local-media evidence remains applicable; offline flower pilot and production/rendering regressions passed.

### B3 — graphics, intentional dissolves and source-bound protection

Tested source SHA: `42528870292bbda17c43f9941d8a4da66a8d1842`. Result: **307 combined passed (135.31s) at f323eb8; subsequent preservation 16 passed/105 deselected (9.10s) at d57d5fa; planner 9 passed/146 deselected (3.74s) at c2f192b; final Gateway-to-graphic 1 passed (1.44s) at 4252887. Zero failures/skips in these final runs.**.
- Base d846cd2; exact A1 dependency 5595466. Full suite f323eb8 and subsequent targeted sources/commands recorded separately.
- CR-024/REN-NEW-006 VERIFIED; REN-NEW-009 PARTIAL for automatic evidence/integration.
- Real decoded 36-frame 3s 320x180 12fps H.264 fixture passed technical QC; contacts committed, no MP4 binaries.
- Existing renderer/Gateway preserved; no reserved CR-014/003/008 implementation or frontend redesign.
- B-NEW-006 records nonblocking decoded solid-color discrepancy without expanding scope.

### Native compositor — existing engine / immutable Backend context

Tested source SHA: `9b1e76c9fdd54e752acebcdaa4610d9d692fcc35`. Result: **Native combined: 116 passed, 0 failed/skipped/deselected in 171.82s; actual Backend worker export and file-bound QC. Focused corrected 22 passed in 7.59s.**.
- Baseline 4e5a548; consumed exact A2 327f43989752edd7c0de1d95821a9e9918654beb.
- No A-owned production implementation modified; native allowlist remains enforced.
- Real local 24-frame exports, audio normalization, pixel boundaries, source hashes and original version preservation verified.
- Callable and constraints: rendering/NATIVE_EDITOR.md. Public registration remains a genuine A integration dependency.

### W3–W7 offline CLI, native compositor and connected Studio

Tested source SHA: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`. Result: **PARTIAL**.
- Starting production checkpoint 414c0e448fca3a76d2db776378ec4f2a23f2c768. Agent A A2 dependency 327f43989752edd7c0de1d95821a9e9918654beb.
- Windows PowerShell, Python 3.11.15, Node 24.18, Edge and FFmpeg 9.1. Targeted Python 216 passed in 153.97 s. Node 78 passed. Combined Edge 15 passed in 45.3 s. Zero failures, skips or deselections in these final combined invocations.
- CLI dry run and offline flower production succeeded with six simulated requests, zero real provider requests and zero external transfers. Two 640×360 cuts decoded to 336 frames at 24 fps and 14.0 seconds each, with technical QC passing. Both use the same authored fixture and bytes.
- Pilot video SHA-256 be30c0373a2640c9f3be3874c2c948339287a3c5d71f4349d33668e32d65c864. Live exposure remains unverified. No live quality or acceptance is claimed.
- Native adapter callable rendering.editor_adapter:compose. Agent A owns exact callable registration, public job readiness, and Python conformance changes. Existing gate remains closed.

### W7 source-bound manual edit evidence

Tested source SHA: `13d391ad5ffdcbcc163d77a8bbfdea4639e097c1`. Result: **PARTIAL**.
- Targeted Edge mask workflows: 2 passed, zero failed, zero skipped. The supplied mask fixture used real compositing and decoded local output.
- Source hashes and protected IDs are retained on the manual project graph. Stale graph revisions cannot receive an in-flight replacement. Public native semantic jobs still need the Agent A contract.

### W3–W5 final authored card and offline pilot

Tested source SHA: `3cf63fe276d1c6a32c58f100afa6d334b0cdb8fb`. Result: **PARTIAL**.
- 30 targeted Python renderer/creative tests passed in 22.87 s. Prior regression reproduced one failed color assertion. Post-fix 36-frame local media SHA-256 5f9ee32e20926bd2b6a3b201ec890fd8860e5a40ddc81f184b47ffdefc746f16.
- Existing CLI pilot rerendered after the color fix. Technical QC passed on both 336-frame cuts. The unchanged flower fixture media hash is recorded in CONNECTED_CHECKPOINT.json.

### W7 bounded semantic preview and mask registration

Tested source SHA: `37913032df104f322caf5c5dad0e2ee085ccb325`. Result: **PARTIAL**.
- Final affected Python server tests 12 passed in 3.46 s. Final affected browser tests 2 passed in 11.1 s.
- Preceding source checkpoint c395cf37417fbc58250376436c1b2c9a11700256 passed 79 Node and 15 Edge tests in the full applicable JS/browser invocations. Zero failures or skips in these final invocations.

### Production admission and deliberate replicates

Tested source SHA: `4be712cb62f50910536f37da4b3489c856295e56`. Result: **PARTIAL**.
- Baseline 065cfb3cf9716e5c4523b6b2997049dd5761c619. Agent A dependency e2140e8e68dd20f7e78ff87a602510dbe3dff437.
- Offline quote and exact test commands are in LIVE_ADMISSION_CHECKPOINT.json.
- No paid inference or external transfer. Final-cut Core pricing and cross-attempt Backend journal integration remain with Agent A. Frontend changes deferred.
- Exact source suite: 283 passed in 140.65 s, zero failed, skipped or deselected. Focused suite: 5 passed, zero failed or skipped, 22 deselected.
- Stage 0 offline CLI used 28 fake attempts. It rejected the negative control and refused the clip on camera:s2. Evidence includes the measured asset hashes and check states.
- Unpriced dry manifest: Stage 0 71 requests, Stage 1 smoke 256 requests, USD bound unknown for both.

### Scoped preservation, exact continuity and protected source geometry

Tested source SHA: `8ec12735b99518defe416e196055edcdc26312ec`. Result: **PARTIAL**.
- Starting production SHA a69b2db511b52b991c96e3d82774bafe2c59e007. Agent A published dependencies unchanged.
- Combined production, renderer, native compositor and HAPE suite at c6ce8cbbbfa300f6d5962e2f28f8d192e61d9e7e: 233 passed and 2 failed in 222.26 s. Both failures were the existing global audio repair commands caught by the new full-cut guard.
- Final targeted repair suite: 9 passed, zero failed or skipped, 104 deselected in 37.87 s. Explicit global audio replacement/remix retain the coded video. Full combined suite was not repeated after this guard-only fix.
- Decoded continuity proof: five frames, outgoing RGB [0,14,255], source ticks [1,3,0,1]. The render passed technical QC. See PRESERVATION_CHECKPOINT.json.
- Current owner dependencies and integration prerequisites are listed in PRESERVATION_HANDOFF.md. No model qualification or public native export was assumed.

### Watchable offline delivery and structured brief CLI

Tested source SHA: `f69b65b7d70c28221faaaaabe3e7a1d5f39dd8ed`. Result: **PARTIAL**.
- Affected production, rendering, HAPE, repair, native worker and CLI regression: 267 passed, zero failed or skipped in 196.99 s.
- Five complete local MP4s decoded through video and audio: one 14 s filmed edit with an authored score, plus four retained 12 s HAPE parent/child fixture cuts.
- Core selected the improved fixture child and rolled back in the regressed scenario. The evaluator states were scripted. No paid generation, live quality evaluation or external transfer was performed.
- Exact launch commands are in VIDEO_CLI.md. Account-verified prices, reviewed route qualifications and authorized Core final-cut evaluation remain live gates.

## Assigned observation status

| ID | Status | Current location | Limitation / next action |
|---|---|---|---|
| AG-005 | VERIFIED | `agent/planner.py:106` | Advisory comparison is not empirical artistic-quality evidence. |
| AG-006 | PARTIAL | `agent/planner.py:206` | No account-verified planner price is supplied. |
| AG-007 | VERIFIED | `agent/planner.py:105` | Fallback remains available for diagnostic previsualization; no automatic new paid recovery attempts added. |
| AG-008 | VERIFIED | `creative/research.py:37` | Research is restricted to approved sources. Open web discovery is outside this evidence. |
| CR-001 | VERIFIED | `creative/production.py:124` | No paid model capability or artistic improvement claimed. Cache invalidation is conservative when any plan requirement changes. |
| CR-002 | VERIFIED | `creative/animatic_plan.py:1` | Diagnostic animatics do not realize production visuals/audio. Concept reviews are advisory, not independently measured originality. Source cache is scoped to one validation invocation; final output remains independently checked. |
| CR-003 | PARTIAL | `creative/evaluation_adapter.py:42` | Production and renderer now use W1 helpers. Cancellation cannot terminate Python threads; residual work is tracked by Core. Offline reference-edit fixture preparation still performs local authored audio synthesis synchronously. |
| CR-004 | VERIFIED | `creative/experiments/run_flower_pilot.py:111` | No live mode, paid inference or external transfer. Actual identity/action capability, account-specific price bounds and priced evaluation subrequest graph remain unverified. Maximum total cost is unknown; authorization is $0. |
| CR-005 | VERIFIED | `creative/experiments/prepare_flower_pilot.py:13` | No live mode, paid inference or external transfer. Actual identity/action capability, account-specific price bounds and priced evaluation subrequest graph remain unverified. Maximum total cost is unknown; authorization is $0. |
| CR-006 | PARTIAL | `creative/route_selection.py:118` | Total live affordability, account upload cost and final-cut Core planning/critics need verified inputs. Creative quote is a subgraph quote. |
| CR-007 | VERIFIED | `creative/media.py:140` | HTTP transfer is tested with explicit fake responses; no live download or paid generation capability is claimed. |
| CR-008 | PARTIAL | `creative/media.py:67` | Renderer process-tree helper adaptation remains outstanding; small synchronous cache reads remain. |
| CR-009 | VERIFIED | `creative/media.py:140` | HTTP transfer is tested with explicit fake responses; no live download or paid generation capability is claimed. |
| CR-010 | VERIFIED | `creative/planning.py:307` | Generated visual adherence and artistic quality require later authorized media evaluation. Free prose typography cannot confer font approval. Explicit scene camera/lighting govern motion. |
| CR-011 | VERIFIED | `creative/concept_selection.py:1` | Diagnostic animatics do not realize production visuals/audio. Concept reviews are advisory, not independently measured originality. Source cache is scoped to one validation invocation; final output remains independently checked. |
| CR-012 | VERIFIED | `creative/concept_selection.py:1` | Diagnostic animatics do not realize production visuals/audio. Concept reviews are advisory, not independently measured originality. Source cache is scoped to one validation invocation; final output remains independently checked. |
| CR-013 | PARTIAL | `creative/route_selection.py:68` | No human-reviewed real s2/s3 qualifications or verified route prices are provided. Schema compliance is not capability evidence. |
| CR-014 | PARTIAL | `creative/claim_context.py:34` | PARTIAL: entity/relation/unit entailment still requires implementation; a literal number from an unrelated product must not be treated as authorized commercial evidence. |
| CR-015 | VERIFIED | `creative/planning.py:333` | Real generated visual quality remains unmeasured. |
| CR-016 | VERIFIED | `creative/planning.py:47` | Stable IDs and source spans do not prove semantic entailment or source approval for an unrelated product. Historical fixture outputs are preserved, not rewritten into current results. |
| CR-017 | VERIFIED | `creative/production.py:351` | Approved source-selection option implemented; no audio-generation provider. Metadata matching does not certify artistic suitability. Automatic voice/timed SFX and mixed silence/music remain unsupported and explicitly blocked. |
| CR-018 | VERIFIED | `creative/production.py:350` | Artistic composition and intentional framing are separate checks. |
| CR-019 | VERIFIED | `creative/production.py:204` | Current provider qualification and price checks still apply. |
| CR-020 | VERIFIED | `creative/production.py:618` | Supports independent shots and per-shot keyframe/evaluation/motion dependencies; cross-shot generated-input binding is explicitly unavailable. Offline concurrency tests do not prove live provider performance or quality. |
| CR-021 | VERIFIED | `creative/media.py:130` | HTTP transfer is tested with explicit fake responses; no live download or paid generation capability is claimed. |
| CR-022 | PARTIAL | `core/providers.py:684` | Backend retries must stay disabled for paid jobs until Agent A binds attempts to a reconciled journal. Incomplete paid work requires operator reconciliation. |
| CR-023 | VERIFIED | `creative/continuity.py:42` | The contact sheet samples source frames before compositing. Real perceptual quality and whole-clip identity still require qualified evaluation. |
| CR-024 | VERIFIED | `rendering/production_intent.py:9` | Small explicit fade primitives only; unavailable instructions block, no default green-line substitution. |
| CR-025 | VERIFIED | `creative/production.py:349` | Supports approved local soundtrack replacement/remix/removal. Local SFX-only repair and autonomous authorized audio selection remain separate work. Audio artistic quality not evaluated. |
| CR-026 | VERIFIED | `creative/production.py:67` | Live budget and provider authorization are separate gates. If newer evidence contradicts the old interval, an explicit edit is required. |
| CR-027 | PARTIAL | `creative/experiments/hape_offline_e2e.py:29` | Real output quality and human review require a separately authorized test. |
| CR-028 | VERIFIED | `creative/research.py:72` | Source catalogs and permissions are operator inputs. No brand approval is inferred. |
| CR-029 | VERIFIED | `creative/research.py:22` | Approved source discovery is still bounded supplied-source collection, not autonomous discovery. |
| CR-030 | PARTIAL | `creative/route_selection.py:68` | No human-reviewed real s2/s3 qualifications or verified route prices are provided. Schema compliance is not capability evidence. |
| CR-031 | BLOCKED | `creative/route_selection.py:118` | Account-verified FLUX, motion, VLM, OCR and upload amounts are absent. Positive upload prices require Gateway monetary accounting. |
| REN-NEW-001 | VERIFIED | `rendering/probe_cache.py:1` | Diagnostic animatics do not realize production visuals/audio. Concept reviews are advisory, not independently measured originality. Source cache is scoped to one validation invocation; final output remains independently checked. |
| REN-NEW-002 | VERIFIED | `rendering/probe.py:113` | No live-model quality claim. Other renderer observations retain separate statuses. |
| REN-NEW-003 | VERIFIED | `rendering/probe.py:102` | No live-model quality claim. Other renderer observations retain separate statuses. |
| REN-NEW-004 | VERIFIED | `rendering/render.py:92` | No live-model quality claim. Other renderer observations retain separate statuses. |
| REN-NEW-005 | VERIFIED | `rendering/color.py:7` | No HDR tone mapping, ICC verification or artistic grading. Untagged sources remain assumed SDR, explicitly warned. Tagged sRGB transfer currently unsupported. |
| REN-NEW-006 | VERIFIED | `rendering/production_intent.py:39` | Cuts and <=1s dissolves only; verified usable source handles required. Artistic suitability remains unevaluated. |
| REN-NEW-007 | VERIFIED | `rendering/timeline.py:381` | Renderer supports explicit tracks, not autonomous sound design. Creative soundtrack repair rejects a multi-track parent until exact source-layer repair binding exists. No listening/artistic sound-quality assessment. |
| REN-NEW-008 | VERIFIED | `rendering/typography.py:246` | Checks renderer-created text boxes, not lettering baked into source footage or protected subject/logo visibility (REN-NEW-009). Does not measure aesthetic readability. |
| REN-NEW-009 | PARTIAL | `rendering/production_intent.py:69` | A normalized source needs a new hash-bound protected-region report. Automatic generated-subject localization and intentional obstruction authoring remain unavailable. |
| REN-NEW-010 | VERIFIED | `rendering/timeline.py:202` | No live-model quality claim. Other renderer observations retain separate statuses. |
| REN-NEW-011 | VERIFIED | `rendering/qc.py:45` | No live-model quality claim. Other renderer observations retain separate statuses. |
| REN-NEW-012 | VERIFIED | `rendering/trace.py:44` | No live-model quality claim. Other renderer observations retain separate statuses. |
| REN-NEW-013 | VERIFIED | `rendering/batch.py:90` | Historical starter assets must be supplied; no regeneration or relocation assumed. Actual execution tested on Windows, not claimed on Linux/macOS. |
| BE-040 | VERIFIED | `backend/client.js:43` | Caller/UI must retain jobId and cursor to resume. This package does not provide durable server sessions or W6 production streaming. |
| BE-041 | VERIFIED | `backend/client.js:50` | Caller/UI must retain jobId and cursor to resume. This package does not provide durable server sessions or W6 production streaming. |
| BE-042 | VERIFIED | `backend/client.js:44` | Ambiguous individual uploads stop for reconciliation. |
| BE-043 | PARTIAL | `backend/client.js:60` | Actual Range bytes and local playback verified. Large-preview browser memory was not measured. |
| FE-001 | VERIFIED | `frontend/src/product.js:94` | Local fixture exercises the real Backend lifecycle. |
| FE-002 | PARTIAL | `frontend/src/backend-session.js:53` | Server semantic layers still need a registered source-bound package. |
| FE-003 | PARTIAL | `frontend/src/backend-session.js:29` | Rejected diagnostics tested as data. A rejected real Core run was not rendered in the browser fixture. |
| FE-004 | PARTIAL | `frontend/src/product.js:31` | Client distinguishes request acknowledgement from terminal state. Automatic terminal confirmation remains open. |
| FE-005 | PARTIAL | `frontend/src/backend-session.js:6` | Complete coverage of all Core quality and route errors is not established. |
| FE-006 | PARTIAL | `frontend/src/product.js:44` | Custom creator Blob ownership failure and active-media lifetime are not independently covered. |
| FE-007 | PARTIAL | `frontend/src/reference-draft.js:15` | Reload recovery verified. Browser quota exhaustion was not directly injected. |
| FE-008 | VERIFIED | `frontend/src/product.js:86` | Test transport uses authored local fixtures. |
| FE-009 | DEFERRED | `frontend/src/contracts.js:30` | Stable Agent A Core report publishing and frontend EvaluationReport display remain incomplete. Evaluator migration is excluded from this assignment. |
| FE-010 | DEFERRED | `frontend/src/contracts.js:103` | Rendered production timelines bind the registered video hash. Full evaluator subject/plan/fingerprint contract remains open. Evaluator migration remains an owner dependency. |
| FE-011 | VERIFIED | `frontend/src/contracts.js:97` | Canonical Backend graph integration awaits Agent A W6. |
| FE-012 | PARTIAL | `frontend/src/editor-import.js:8` | Legacy trace-only file lookup has separate basename compatibility. |
| FE-013 | VERIFIED | `frontend/src/contracts.js:13` | Legacy reports without explicit report IDs use candidate identity; revisions require new report IDs. |
| FE-014 | PARTIAL | `frontend/src/editor-state.js:21` | PARTIAL: complete stale-mask source-hash/coverage checks and A-owned Backend schema mirror remain outstanding. |
| FE-015 | PARTIAL | `frontend/src/editor-state.js:21` | PARTIAL: frontend validation and conformance fixtures published; Backend mirror is Agent A-owned and not yet consumed. |
| FE-016 | VERIFIED | `frontend/src/editor-state.js:21` | Frontend boundary verified; Backend mirror/integration and native compositor remain separate requirements. No full G7 readiness claim. |
| FE-017 | PARTIAL | `frontend/src/editor-state.js:57` | An explicit held interval has not been exhaustively verified under every trim gesture. |
| FE-018 | VERIFIED | `frontend/src/editor-state.js:21` | Frontend boundary verified; Backend mirror/integration and native compositor remain separate requirements. No full G7 readiness claim. |
| FE-019 | PARTIAL | `frontend/src/backend-session.js:103` | Server version restore works through the saved pointer. Undo history across reload is not reconstructed. |
| FE-020 | VERIFIED | `frontend/src/editor-import.js:9` | Legacy-only fallback is labeled. |
| FE-021 | PARTIAL | `frontend/src/editor-import.js:5` | Full crosswalk for all production fields and exact dissolve parity are not certified. |
| FE-022 | BLOCKED | `frontend/src/editor-import.js:34` | Positive gain remains blocked by the published Python editor schema and needs a shared gain contract before parity can be claimed. |
| FE-023 | PARTIAL | `rendering/editor_adapter.py:16` | Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance. |
| FE-024 | VERIFIED | `frontend/src/editor-scene.js:101` | Cache byte accounting estimates RGBA payload and excludes browser decoder overhead; per-source admission limits remain FE-008. |
| FE-025 | PARTIAL | `frontend/src/editor-scene.js:13` | No representative production playback throughput benchmark or GPU acceleration was executed. |
| FE-026 | VERIFIED | `frontend/src/editor-scene.js:17` | Cache byte accounting estimates RGBA payload and excludes browser decoder overhead; per-source admission limits remain FE-008. |
| FE-027 | PARTIAL | `frontend/src/editor-state.js:4` | Native export rejects declared frozen padding. Exhaustive rational-rate parity remains open. |
| FE-028 | PARTIAL | `frontend/src/editor-scene.js:51` | A browser decode/autoplay rejection was not independently injected. |
| FE-029 | PARTIAL | `rendering/editor_adapter.py:16` | Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance. |
| FE-030 | VERIFIED | `frontend/src/editor-scene.js:83` | Cache byte accounting estimates RGBA payload and excludes browser decoder overhead; per-source admission limits remain FE-008. |
| FE-031 | VERIFIED | `frontend/src/backend-session.js:109` | Conflict test uses an explicit contract mock. Actual version save and reload use Backend. |
| FE-032 | VERIFIED | `frontend/src/editor.js:18` | Frontend boundary verified; Backend mirror/integration and native compositor remain separate requirements. No full G7 readiness claim. |
| FE-033 | BLOCKED | `frontend/src/editor.js:90` | Agent A job API currently admits generate, ingest, decompose and export. No typed scoped semantic repair job is exposed. |
| FE-034 | VERIFIED | `frontend/src/editor-state.js:41` | Applies to linked original audio and attached masks. |
| FE-035 | VERIFIED | `frontend/src/editor-state.js:34` | Existing manually authored independent audio remains independent. |
| FE-036 | VERIFIED | `frontend/scripts/editor_server.py:292` | Connected server semantic registration is a separate owner dependency. |
| FE-037 | PARTIAL | `frontend/src/editor.js:225` | Native server semantic versions are unavailable. |
| FE-038 | PARTIAL | `frontend/src/editor.js:216` | Concurrent browser mutation fixture and server semantic editing remain unverified. |
| FE-039 | PARTIAL | `frontend/src/editor-scene.js:63` | Concurrent media seek/audio synchronization still needs review; canonical Backend graph mapping awaits W6. |
| FE-040 | VERIFIED | `frontend/src/pointer-gesture.js:2` | Cancellation dispatch is deterministic. Real drag and trim run in Edge. |
| FE-041 | VERIFIED | `frontend/src/editor.js:26` | Legacy and connected editor commits share the validator. |
| FE-042 | PARTIAL | `rendering/editor_adapter.py:16` | Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance. |
| FE-043 | PARTIAL | `frontend/src/editor.js:274` | Public native export and terminal cancellation still depend on integrated registration and verification. |
| FE-044 | PARTIAL | `frontend/src/editor.js:291` | Normal frames checked. A null encoder return was not directly injected. |
| FE-045 | VERIFIED | `frontend/scripts/editor_server.py:20` | Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs. |
| FE-046 | VERIFIED | `frontend/src/product.js:94` | The fixture advertises only configured capabilities. |
| FE-047 | VERIFIED | `frontend/scripts/editor_server.py:58` | Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs. |
| FE-048 | VERIFIED | `frontend/scripts/editor_server.py:66` | Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs. |
| FE-049 | VERIFIED | `frontend/scripts/editor_server.py:94` | Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs. |
| FE-050 | PARTIAL | `frontend/scripts/editor_server.py:134` | Actual model confidence evidence and standard Backend production browser workflow remain incomplete. |
| FE-051 | BLOCKED | `frontend/scripts/editor_server.py:167` | Existing conformance fixtures expose remaining Backend/client schema differences. Agent A owns the Python Backend validator. |
| FE-052 | VERIFIED | `frontend/scripts/legacy_exports.py:78` | An interrupted render requires a new export. |
| FE-053 | VERIFIED | `frontend/scripts/legacy_exports.py:41` | Old unindexed render directories are preserved. |
| FE-054 | VERIFIED | `frontend/scripts/legacy_exports.py:98` | The legacy frame route separately caps each encoded PNG at 16 MiB. |
| FE-055 | PARTIAL | `rendering/editor_adapter.py:16` | Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance. |
| FE-056 | PARTIAL | `rendering/editor_adapter.py:16` | Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance. |
| FE-057 | VERIFIED | `frontend/scripts/editor_server.py:229` | Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs. |
| FE-058 | PARTIAL | `frontend/tests/browser/editor.spec.js:1` | Actual model confidence evidence and standard Backend production browser workflow remain incomplete. |

## Reviewed observation evidence

### AG-005 — VERIFIED

Current source: `agent/planner.py:106`. Implementation commit: `03a551107ceba002cae72e624a1698eb4c0146ab`.
- Reproduction: New deterministic regressions executed and failed before the behavior fix.
- Root cause: Valid but weaker critic rewrites replaced the selected draft without supported comparison.
- Implementation: Retain original unless literal production changes support a non-regressing rubric improvement.
- Regression: `tests/test_creative_planning.py`
- Actual result: Merged W1 checkpoint bbfb5d2: 102 Python planning/production tests and 26 Node client/editor tests passed. Frontend f60a0e7: all 10 existing browser tests passed.
- Remaining: Advisory comparison is not empirical artistic-quality evidence.

### AG-006 — PARTIAL

Current source: `agent/planner.py:206`. Implementation commit: `4be712cb62f50910536f37da4b3489c856295e56`.
- Reproduction: At 5a3ab37, diagnostic fallback Candidate.degraded was empty; new regression failed before the fix.; A paid-classified fake planner with no cost bound is refused before transport submission and retains the skipped_budget failure and attempt ID.; Offline fixtures cover the exact route, a different model, an oversized UTF-8 input and refusal of unknown prices.
- Root cause: Planning request lacks verified cost upper bound.
- Implementation: Admit an exact planning endpoint/model upper price for the measured UTF-8 input and maximum output tokens. Pass it to the shared Gateway.
- Regression: `tests/test_creative_planning.py`, `tests/test_creative_production.py`
- Actual result: Offline fixtures cover the exact route, a different model, an oversized UTF-8 input and refusal of unknown prices.
- Remaining: No account-verified planner price is supplied.

### AG-007 — VERIFIED

Current source: `agent/planner.py:105`. Implementation commit: `2e3349ffd7327e2c9b5f1f2d77cb86dfa05a611e`.
- Reproduction: At 5a3ab37, diagnostic fallback Candidate.degraded was empty; new regression failed before the fix.; A paid-classified fake planner with no cost bound is refused before transport submission and retains the skipped_budget failure and attempt ID.
- Root cause: Fallback status was private planner metadata only, disconnected from mandatory candidate provenance gates; planner call still lacks verified route pricing.
- Implementation: Mark template output DEGRADED_DIAGNOSTIC and propagate plan:diagnostic_grounded_fallback into Candidate.degraded; retain redacted planner blocker and shared attempt IDs. W2 gateway continues refusing unpriced paid production calls.
- Regression: `tests/test_creative_production.py`, `tests/test_creative_planning.py`
- Actual result: 115 offline planning/production tests passed in 7.94s.
- Remaining: Fallback remains available for diagnostic previsualization; no automatic new paid recovery attempts added.

### AG-008 — VERIFIED

Current source: `creative/research.py:37`. Implementation commit: `e2140e8e68dd20f7e78ff87a602510dbe3dff437`.
- Reproduction: Three deterministic async planner regressions failed at ca676d6: configured approved catalog was ignored; unmatched and unavailable catalog content produced no explicit research limitations.; Offline planner tests verified discovery and explicit unavailable status on unmatched and unusable snapshots.
- Root cause: Research depends on supplied sources.
- Implementation: Discover bounded preapproved catalog snapshots and report explicitly unavailable research otherwise.
- Regression: `tests/test_creative_planning.py`, `tests/test_creative_production.py`
- Actual result: Offline planner tests verified discovery and explicit unavailable status on unmatched and unusable snapshots.
- Remaining: Research is restricted to approved sources. Open web discovery is outside this evidence.

### CR-001 — VERIFIED

Current source: `creative/production.py:124`. Implementation commit: `9bb293e8730af5c718a2de1e3d63c2e164fc5218`.
- Reproduction: Six deterministic regressions failed at 708d6c2 before the fix: requirement-cache collision, absent still evidence, sampled-range trim, lost parent metadata, mixed-target instruction leak and missing typed silence.; Real overlay repair: parent and child decoded with technical QC; 144 frames each; parent and child cut hashes differ; all approved photo/audio asset IDs and hashes unchanged.
- Root cause: Target/global instruction ambiguity, incomplete cache requirement projection and direct Candidate construction bypassed published contracts.
- Implementation: Scope instructions to exact stage; bind cache decisions to canonical plan hash plus W2 checkpoint; preserve keyframe and motion reports; use W1 derive_child with unchanged assets and cumulative provenance.
- Regression: `tests/test_creative_planning.py`, `tests/test_creative_production.py`, `tests/test_production_rendering.py`
- Actual result: 237 planning/production/I-O/rendering and W1/W2 contract tests passed in 35.15s. Real repair alone passed in 11.43s.
- Remaining: No paid model capability or artistic improvement claimed. Cache invalidation is conservative when any plan requirement changes.

### CR-002 — VERIFIED

Current source: `creative/animatic_plan.py:1`. Implementation commit: `399d07d1251e8657b2b356426ecf91e0fbbb301d`.
- Reproduction: Consumed supplied implementations 1fd1e90135534d80152aeb12ed94c70ef1084ab9 and d64bb92570e02e622f828fe2fd0e9fdbfa28a088 through exact A integration checkpoint 5ac2da81992d779d6aedd462c46f76a379640f3c; original regressions retained, not reimplemented.
- Root cause: Original positional/lexical concept selection, fixed demo animatic and repeated source verification are addressed by the supplied isolated recovery implementation.
- Implementation: Reuse supplied bounded mechanism/visual-beat and advisory concept comparison; generic diagnostic Plan animatic through existing renderer; per-validation successful source probe/decode reuse with rehashed bytes and unchanged final QC.
- Regression: `tests/test_concept_selection.py`, `tests/test_creative_planning.py`, `tests/test_creative_production.py`, `tests/test_plan_animatic.py`, `rendering/tests/test_probe_cache_unit.py`, `rendering/tests/test_probe_cache_integration.py`, `rendering/tests/test_recovery.py`
- Actual result: Exact merged 399d07d: 203 passed in 29.99s; failed=0 skipped=0 deselected=0. Prior supplied A count of 176 is historical, not substituted for this run.
- Remaining: Diagnostic animatics do not realize production visuals/audio. Concept reviews are advisory, not independently measured originality. Source cache is scoped to one validation invocation; final output remains independently checked.

### CR-003 — PARTIAL

Current source: `creative/evaluation_adapter.py:42`. Implementation commit: `0b0a358d2503c2922996597c8ac2c13803052f14`.
- Reproduction: Three new regressions failed at c3e4144 before the fix: arbitrary local result accepted, buffered media fetch used, shared process helper bypassed.; Added fault injection for interrupted/invalid JSON publication, hash-mismatched copies, worker cap, disallowed protocols and paid-classified fake local results.; Exact Agent A integration checkpoint e2140e8e68dd20f7e78ff87a602510dbe3dff437 consumed. No independent reimplementation.
- Root cause: Creative media/process operations bypassed published W1 helpers; provider local filenames were implicitly trusted; cache writes replaced valid data directly.
- Implementation: Consume core.modules.call, core.procs.run_bounded, core.fetch.fetch and core.fileops for capped tracked workers, streamed/hash-verified atomic files and explicit offline-only local fixture roots. Renderer FFmpeg calls now also use W1 process-tree execution and active Core stage deadlines.
- Regression: `tests/test_recovery_media_deadlines.py`, `tests/test_execution.py`
- Actual result: Agent A merged ChatGPT’s candidate under e2140e8. Its targeted tests passed in the integrated offline suite. Owner status remains PARTIAL.
- Remaining: Production and renderer now use W1 helpers. Cancellation cannot terminate Python threads; residual work is tracked by Core. Offline reference-edit fixture preparation still performs local authored audio synthesis synchronously.

### CR-004 — VERIFIED

Current source: `creative/experiments/run_flower_pilot.py:111`. Implementation commit: `79bbcc8b18f4bca2b8af6be2c26584325e31584a`.
- Reproduction: CR-005 reproduced before the fix: preparation wrote reference URIs for creative/fixtures despite writing the bytes into a different requested directory.; Actual CLI dry-run wrote six enumerated requests, requiring shared keyframes before four matched motion requests.; Offline fake transport submitted six requests through one W1 Gateway and produced two actual 336-frame, 14-second, 640x360 local cuts. Shared anchor hashes were preserved.; Public OpenAPI schemas retrieved without authentication/inference; full-response hashes recorded in creative/fixtures/provider-schema-snapshot.json.
- Root cause: Experiment was a specification without an executable control-flow runner; reference paths assumed one machine layout; API support/pricing evidence was insufficiently bound to actual inputs.
- Implementation: Executable dry-run/offline-only runner consumes the existing production executor, Core configuration/gateway/deadline/journal and renderer. Explicit path bases and source hashes. Paid generation arguments validated against recorded public schemas; unknown paid routes refused. Stale H3 cost removed.
- Regression: `tests/test_creative_pilot.py`, `tests/test_creative_production.py`
- Actual result: 251 production/planning/I-O/pilot/rendering and W1/W2 integration tests passed in 54.53s; pilot-specific 12 passed in 23.21s.
- Remaining: No live mode, paid inference or external transfer. Actual identity/action capability, account-specific price bounds and priced evaluation subrequest graph remain unverified. Maximum total cost is unknown; authorization is $0.

### CR-005 — VERIFIED

Current source: `creative/experiments/prepare_flower_pilot.py:13`. Implementation commit: `79bbcc8b18f4bca2b8af6be2c26584325e31584a`.
- Reproduction: CR-005 reproduced before the fix: preparation wrote reference URIs for creative/fixtures despite writing the bytes into a different requested directory.; Actual CLI dry-run wrote six enumerated requests, requiring shared keyframes before four matched motion requests.; Offline fake transport submitted six requests through one W1 Gateway and produced two actual 336-frame, 14-second, 640x360 local cuts. Shared anchor hashes were preserved.; Public OpenAPI schemas retrieved without authentication/inference; full-response hashes recorded in creative/fixtures/provider-schema-snapshot.json.
- Root cause: Experiment was a specification without an executable control-flow runner; reference paths assumed one machine layout; API support/pricing evidence was insufficiently bound to actual inputs.
- Implementation: Executable dry-run/offline-only runner consumes the existing production executor, Core configuration/gateway/deadline/journal and renderer. Explicit path bases and source hashes. Paid generation arguments validated against recorded public schemas; unknown paid routes refused. Stale H3 cost removed.
- Regression: `tests/test_creative_pilot.py`, `tests/test_creative_production.py`
- Actual result: 251 production/planning/I-O/pilot/rendering and W1/W2 integration tests passed in 54.53s; pilot-specific 12 passed in 23.21s.
- Remaining: No live mode, paid inference or external transfer. Actual identity/action capability, account-specific price bounds and priced evaluation subrequest graph remain unverified. Maximum total cost is unknown; authorization is $0.

### CR-006 — PARTIAL

Current source: `creative/route_selection.py:118`. Implementation commit: `4be712cb62f50910536f37da4b3489c856295e56`.
- Reproduction: CR-005 reproduced before the fix: preparation wrote reference URIs for creative/fixtures despite writing the bytes into a different requested directory.; Actual CLI dry-run wrote six enumerated requests, requiring shared keyframes before four matched motion requests.; Offline fake transport submitted six requests through one W1 Gateway and produced two actual 336-frame, 14-second, 640x360 local cuts. Shared anchor hashes were preserved.; Public OpenAPI schemas retrieved without authentication/inference; full-response hashes recorded in creative/fixtures/provider-schema-snapshot.json.; Synthetic one-shot exposure bound 126 requests, including 84 uploads, 38 VLM, 2 OCR and 2 generation calls. Insufficient remaining allowance and stale prices block.
- Root cause: Six evaluated materials may require more than six API calls.
- Implementation: Count exact qualified subroutes and conservative cold asset, continuity and upload checks. Check remaining Gateway allowance before transfers.
- Regression: `tests/test_creative_production.py`, `tests/test_production_admission_restart.py`, `tests/test_quality_pilot.py`
- Actual result: Synthetic one-shot exposure bound 126 requests, including 84 uploads, 38 VLM, 2 OCR and 2 generation calls. Insufficient remaining allowance and stale prices block.
- Remaining: Total live affordability, account upload cost and final-cut Core planning/critics need verified inputs. Creative quote is a subgraph quote.

### CR-007 — VERIFIED

Current source: `creative/media.py:140`. Implementation commit: `c09da776f7e5a9aa81fa2bcbf82ad704051ffb90`.
- Reproduction: Three new regressions failed at c3e4144 before the fix: arbitrary local result accepted, buffered media fetch used, shared process helper bypassed.; Added fault injection for interrupted/invalid JSON publication, hash-mismatched copies, worker cap, disallowed protocols and paid-classified fake local results.
- Root cause: Creative media/process operations bypassed published W1 helpers; provider local filenames were implicitly trusted; cache writes replaced valid data directly.
- Implementation: Consume core.modules.call, core.procs.run_bounded, core.fetch.fetch and core.fileops for capped tracked workers, streamed/hash-verified atomic files and explicit offline-only local fixture roots.
- Regression: `tests/test_creative_io.py`, `tests/test_creative_production.py`
- Actual result: 211 owned offline tests passed in 137.35s, including bounded real FFmpeg renders; 65 focused I/O/production tests passed before the final hash-copy extension.
- Remaining: HTTP transfer is tested with explicit fake responses; no live download or paid generation capability is claimed.

### CR-008 — PARTIAL

Current source: `creative/media.py:67`. Implementation commit: `c09da776f7e5a9aa81fa2bcbf82ad704051ffb90`.
- Reproduction: Three new regressions failed at c3e4144 before the fix: arbitrary local result accepted, buffered media fetch used, shared process helper bypassed.; Added fault injection for interrupted/invalid JSON publication, hash-mismatched copies, worker cap, disallowed protocols and paid-classified fake local results.; Exact Agent A integration checkpoint e2140e8e68dd20f7e78ff87a602510dbe3dff437 consumed. No independent reimplementation.
- Root cause: Creative media/process operations bypassed published W1 helpers; provider local filenames were implicitly trusted; cache writes replaced valid data directly.
- Implementation: Consume core.modules.call, core.procs.run_bounded, core.fetch.fetch and core.fileops for capped tracked workers, streamed/hash-verified atomic files and explicit offline-only local fixture roots.
- Regression: `tests/test_recovery_media_deadlines.py`, `tests/test_creative_production.py`
- Actual result: Agent A merged ChatGPT’s candidate under e2140e8. Its targeted tests passed in the integrated offline suite. Owner status remains PARTIAL.
- Remaining: Renderer process-tree helper adaptation remains outstanding; small synchronous cache reads remain.

### CR-009 — VERIFIED

Current source: `creative/media.py:140`. Implementation commit: `c09da776f7e5a9aa81fa2bcbf82ad704051ffb90`.
- Reproduction: Three new regressions failed at c3e4144 before the fix: arbitrary local result accepted, buffered media fetch used, shared process helper bypassed.; Added fault injection for interrupted/invalid JSON publication, hash-mismatched copies, worker cap, disallowed protocols and paid-classified fake local results.
- Root cause: Creative media/process operations bypassed published W1 helpers; provider local filenames were implicitly trusted; cache writes replaced valid data directly.
- Implementation: Consume core.modules.call, core.procs.run_bounded, core.fetch.fetch and core.fileops for capped tracked workers, streamed/hash-verified atomic files and explicit offline-only local fixture roots.
- Regression: `tests/test_creative_io.py`, `tests/test_creative_production.py`
- Actual result: 211 owned offline tests passed in 137.35s, including bounded real FFmpeg renders; 65 focused I/O/production tests passed before the final hash-copy extension.
- Remaining: HTTP transfer is tested with explicit fake responses; no live download or paid generation capability is claimed.

### CR-010 — VERIFIED

Current source: `creative/planning.py:307`. Implementation commit: `11ed141c2633100acfcf55985656a028ea2324dd`.
- Reproduction: At fae5e9a, selected composition/camera/continuity/type controls were omitted from prompt compilation and explicit art rendering did not compile into a plan.; See agent_b_evidence/B1_CREATIVE_REALIZATION.json for actual local media hashes and tests.
- Root cause: Art specification and deterministic production controls were disconnected.
- Implementation: Compile composition/camera/lighting/palette/materials/atmosphere/continuity into prompts; preserve timing/audio intent; validate exact renderer controls and approved font hashes before generation; no universal look.
- Regression: `tests/test_creative_realization.py`, `tests/test_creative_production.py`
- Actual result: B1 combined: 229 passed, 0 failed/skipped/deselected in 77.17s; focused 8 passed, 80 deselected in 6.47s.
- Remaining: Generated visual adherence and artistic quality require later authorized media evaluation. Free prose typography cannot confer font approval. Explicit scene camera/lighting govern motion.

### CR-011 — VERIFIED

Current source: `creative/concept_selection.py:1`. Implementation commit: `399d07d1251e8657b2b356426ecf91e0fbbb301d`.
- Reproduction: Consumed supplied implementations 1fd1e90135534d80152aeb12ed94c70ef1084ab9 and d64bb92570e02e622f828fe2fd0e9fdbfa28a088 through exact A integration checkpoint 5ac2da81992d779d6aedd462c46f76a379640f3c; original regressions retained, not reimplemented.
- Root cause: Original positional/lexical concept selection, fixed demo animatic and repeated source verification are addressed by the supplied isolated recovery implementation.
- Implementation: Reuse supplied bounded mechanism/visual-beat and advisory concept comparison; generic diagnostic Plan animatic through existing renderer; per-validation successful source probe/decode reuse with rehashed bytes and unchanged final QC.
- Regression: `tests/test_concept_selection.py`, `tests/test_creative_planning.py`, `tests/test_creative_production.py`, `tests/test_plan_animatic.py`, `rendering/tests/test_probe_cache_unit.py`, `rendering/tests/test_probe_cache_integration.py`, `rendering/tests/test_recovery.py`
- Actual result: Exact merged 399d07d: 203 passed in 29.99s; failed=0 skipped=0 deselected=0. Prior supplied A count of 176 is historical, not substituted for this run.
- Remaining: Diagnostic animatics do not realize production visuals/audio. Concept reviews are advisory, not independently measured originality. Source cache is scoped to one validation invocation; final output remains independently checked.

### CR-012 — VERIFIED

Current source: `creative/concept_selection.py:1`. Implementation commit: `399d07d1251e8657b2b356426ecf91e0fbbb301d`.
- Reproduction: Consumed supplied implementations 1fd1e90135534d80152aeb12ed94c70ef1084ab9 and d64bb92570e02e622f828fe2fd0e9fdbfa28a088 through exact A integration checkpoint 5ac2da81992d779d6aedd462c46f76a379640f3c; original regressions retained, not reimplemented.
- Root cause: Original positional/lexical concept selection, fixed demo animatic and repeated source verification are addressed by the supplied isolated recovery implementation.
- Implementation: Reuse supplied bounded mechanism/visual-beat and advisory concept comparison; generic diagnostic Plan animatic through existing renderer; per-validation successful source probe/decode reuse with rehashed bytes and unchanged final QC.
- Regression: `tests/test_concept_selection.py`, `tests/test_creative_planning.py`, `tests/test_creative_production.py`, `tests/test_plan_animatic.py`, `rendering/tests/test_probe_cache_unit.py`, `rendering/tests/test_probe_cache_integration.py`, `rendering/tests/test_recovery.py`
- Actual result: Exact merged 399d07d: 203 passed in 29.99s; failed=0 skipped=0 deselected=0. Prior supplied A count of 176 is historical, not substituted for this run.
- Remaining: Diagnostic animatics do not realize production visuals/audio. Concept reviews are advisory, not independently measured originality. Source cache is scoped to one validation invocation; final output remains independently checked.

### CR-013 — PARTIAL

Current source: `creative/route_selection.py:68`. Implementation commit: `4be712cb62f50910536f37da4b3489c856295e56`.
- Reproduction: Existing paid fixtures reached generation without an approved capability table; new regression now proves zero submissions for a plan-only capability claim.; Synthetic conformance records prove action/reference/format/latency/cost selection, qualification tampering and configuration drift rejection. No real model qualification inferred.; Synthetic records route valid inputs and reject tampering, mismatched formats, insufficient capability, latency and stale price binding.
- Root cause: Capability ID not bound to actual chosen route.
- Implementation: Consume hash-bound approved local qualification records tied to exact endpoint, arguments, stage, applicable action/camera and reference support.
- Regression: `tests/test_creative_production.py`
- Actual result: Synthetic records route valid inputs and reject tampering, mismatched formats, insufficient capability, latency and stale price binding.
- Remaining: No human-reviewed real s2/s3 qualifications or verified route prices are provided. Schema compliance is not capability evidence.

### CR-014 — PARTIAL

Current source: `creative/claim_context.py:34`. Implementation commit: `b87119c6e17152ead22ebe49364519621182abeb`.
- Reproduction: An unused approved-source fact could be changed to text never present in that source while concept validation returned PASS; deterministic regression failed before the source-ledger guard.; Exact Agent A integration checkpoint e2140e8e68dd20f7e78ff87a602510dbe3dff437 consumed. No independent reimplementation.
- Root cause: Validation checked claims against the fact dictionary but did not independently recheck every fact against original source bytes/spans.
- Implementation: Check source SHA, exact character span, duplicate source/fact identities and bound source version for every fact, including unused entries. Existing literal claims and currency guards retained.
- Regression: `tests/test_claim_context.py`, `tests/test_creative_planning.py`
- Actual result: Agent A merged ChatGPT’s candidate under e2140e8. Its targeted tests passed in the integrated offline suite. Owner status remains PARTIAL.
- Remaining: PARTIAL: entity/relation/unit entailment still requires implementation; a literal number from an unrelated product must not be treated as authorized commercial evidence.

### CR-015 — VERIFIED

Current source: `creative/planning.py:333`. Implementation commit: `03a551107ceba002cae72e624a1698eb4c0146ab`.
- Reproduction: New deterministic regressions executed and failed before the behavior fix.
- Root cause: Private cached instructions could diverge from reconstructed selected concept.
- Implementation: Rebuild instructions and preflight complete private shot specifications against the grounded concept.
- Regression: `tests/test_creative_planning.py`
- Actual result: Merged W1 checkpoint bbfb5d2: 102 Python planning/production tests and 26 Node client/editor tests passed. Frontend f60a0e7: all 10 existing browser tests passed.
- Remaining: Real generated visual quality remains unmeasured.

### CR-016 — VERIFIED

Current source: `creative/planning.py:47`. Implementation commit: `b87119c6e17152ead22ebe49364519621182abeb`.
- Reproduction: Four corrected regressions failed at 50b0e34: approved source order changed IDs; appending unrelated source text shifted monetary IDs; event example used array position; unused fact text could override its original span. Initial fixture controls were tightened before counting these failures.
- Root cause: Fact identity was a global list index and an authored example addressed facts[1]; no full ledger source-span/version validation.
- Implementation: Logical fact ID hashes brief ID, source ID and exact fact text independently of position. Source hash/range remain separate version evidence. Deduplicate identical source facts, validate all source spans/hashes, retain source_sha256 as an optional BriefFact extra. Example and fallback resolve facts by meaning/identity rather than array index.
- Regression: `tests/test_creative_planning.py`, `tests/test_creative_production.py`
- Actual result: 130 passed in 7.16s; failed=0 skipped=0 deselected=0. Includes all supplied-brief legacy adapter tests, exact currency/critic invariants and source-order/tamper cases.
- Remaining: Stable IDs and source spans do not prove semantic entailment or source approval for an unrelated product. Historical fixture outputs are preserved, not rewritten into current results.

### CR-017 — VERIFIED

Current source: `creative/production.py:351`. Implementation commit: `c166a3f9f3eae5ba600602b164eca49c10288b02`.
- Reproduction: Five corrected deterministic regressions failed before integration: catalog ignored and missing/unapproved/restricted/changed music did not block generation. An earlier inconsistent fixture failed preflight and was corrected before counting reproduction evidence.
- Root cause: Production only consumed plan.production_audio; no approved source selection ran for declared music intent.
- Implementation: Bounded provenance/rights/hash-backed local music catalog through existing SLON_CREATIVE_CONFIG. Deterministic intent-tag selection with stable IDs, pre-generation decode/duration check, recorded source choice; visual repair reuses parent selection. Required unavailable music blocks; intentional silence remains intentional.
- Regression: `tests/test_creative_production.py`, `tests/test_production_rendering.py`
- Actual result: 84 passed in 42.84s (production and real renderer); added short-source guard then 8 focused passed / 62 deselected in 0.84s. Zero failures/skips.
- Remaining: Approved source-selection option implemented; no audio-generation provider. Metadata matching does not certify artistic suitability. Automatic voice/timed SFX and mixed silence/music remain unsupported and explicitly blocked.

### CR-018 — VERIFIED

Current source: `creative/production.py:350`. Implementation commit: `7a60f8537ae9a8ae8ff5dc120844d6c1e4629082`.
- Reproduction: At W0, the old always-landscape behavior is not reproduced; prior production commit already derives dimensions from aspect.; Actual default landscape, portrait and square renders verified, each six seconds and 144 frames.
- Root cause: Audit source describes behavior superseded by ac69a8f; actual media regression coverage was missing.
- Implementation: Retain aspect-aware production code; add real-media default-format coverage.
- Regression: `tests/test_production_rendering.py::test_cr_018_default_production_format_is_verified_on_real_media`
- Actual result: 3 aspect cases passed in the 189-test owned suite
- Remaining: Artistic composition and intentional framing are separate checks.

### CR-019 — VERIFIED

Current source: `creative/production.py:204`. Implementation commit: `4be712cb62f50910536f37da4b3489c856295e56`.
- Reproduction: Six deterministic regressions failed at 708d6c2 before the fix: requirement-cache collision, absent still evidence, sampled-range trim, lost parent metadata, mixed-target instruction leak and missing typed silence.; Real overlay repair: parent and child decoded with technical QC; 144 frames each; parent and child cut hashes differ; all approved photo/audio asset IDs and hashes unchanged.; Evaluator fingerprint mutation forces re-evaluation of unchanged bytes in the offline regression.
- Root cause: Keyframes/clips checked repeatedly without changes.
- Implementation: Reuse an asset evaluation only under matching evaluator and mandatory inventory fingerprint.
- Regression: `tests/test_creative_production.py`
- Actual result: Evaluator fingerprint mutation forces re-evaluation of unchanged bytes in the offline regression.
- Remaining: Current provider qualification and price checks still apply.

### CR-020 — VERIFIED

Current source: `creative/production.py:618`. Implementation commit: `b0789db1a7d6b1039421f9e34f2aa0aae39f1be7`.
- Reproduction: At bb3f7d5, two independent fake keyframe requests could not meet a bounded two-request barrier: the first timed out because shots executed sequentially (one failed-before regression).
- Root cause: One serial shot loop prevented independent provider work from overlapping despite the shared Gateway having available bounded slots.
- Implementation: Bound active shot tasks at configured 1–4 (default 2), retain per-shot accepted-keyframe-before-motion sequence, reuse authoritative Gateway caps/deadline/admission. Gather in plan order; serialize atomic cache publication; cancel/await siblings on failure. Unsupported cross-shot produced-input dependencies explicitly blocked.
- Regression: `tests/test_creative_production.py`, `tests/test_creative_pilot.py`, `tests/test_production_rendering.py`, `tests/test_execution.py`, `tests/test_execution_r2.py`
- Actual result: 130 production/Core execution tests passed in 15.54s. Final production/pilot/real render suite: 110 passed in 106.46s. Each run failed=0 skipped=0 deselected=0. Fake overlap image=2/video=1; all four cache assets retained; pending sibling cancellation confirmed.
- Remaining: Supports independent shots and per-shot keyframe/evaluation/motion dependencies; cross-shot generated-input binding is explicitly unavailable. Offline concurrency tests do not prove live provider performance or quality.

### CR-021 — VERIFIED

Current source: `creative/media.py:130`. Implementation commit: `c09da776f7e5a9aa81fa2bcbf82ad704051ffb90`.
- Reproduction: Three new regressions failed at c3e4144 before the fix: arbitrary local result accepted, buffered media fetch used, shared process helper bypassed.; Added fault injection for interrupted/invalid JSON publication, hash-mismatched copies, worker cap, disallowed protocols and paid-classified fake local results.
- Root cause: Creative media/process operations bypassed published W1 helpers; provider local filenames were implicitly trusted; cache writes replaced valid data directly.
- Implementation: Consume core.modules.call, core.procs.run_bounded, core.fetch.fetch and core.fileops for capped tracked workers, streamed/hash-verified atomic files and explicit offline-only local fixture roots.
- Regression: `tests/test_creative_io.py`, `tests/test_creative_production.py`
- Actual result: 211 owned offline tests passed in 137.35s, including bounded real FFmpeg renders; 65 focused I/O/production tests passed before the final hash-copy extension.
- Remaining: HTTP transfer is tested with explicit fake responses; no live download or paid generation capability is claimed.

### CR-022 — PARTIAL

Current source: `core/providers.py:684`. Implementation commit: `4be712cb62f50910536f37da4b3489c856295e56`.
- Reproduction: Reviewed current source and existing regression suite at ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945; Paid-classified offline fakes verify a Gateway restart restored before provider ID, no duplicate submit and unknown upload preservation. Same replicate reused, new replicate generated distinct logical IDs.
- Root cause: Stable logical IDs not guaranteed on every paid call.
- Implementation: Durably record pending transport operations before submission, bind deliberate replicate identity, and refuse new Creative work after unknown results.
- Regression: `tests/test_production_admission_restart.py`, `tests/test_creative_production.py`, `tests/test_hape_integration.py`
- Actual result: Paid-classified offline fakes verify a Gateway restart restored before provider ID, no duplicate submit and unknown upload preservation. Same replicate reused, new replicate generated distinct logical IDs.
- Remaining: Backend retries must stay disabled for paid jobs until Agent A binds attempts to a reconciled journal. Incomplete paid work requires operator reconciliation.

### CR-023 — VERIFIED

Current source: `creative/continuity.py:42`. Implementation commit: `c6ce8cbbbfa300f6d5962e2f28f8d192e61d9e7e`.
- Reproduction: At fae5e9a, production gathered shots directly into the renderer without a boundary comparison.; See agent_b_evidence/B1_CREATIVE_REALIZATION.json for actual local media hashes and tests.; Offline continuity, pricing and evaluator-route regressions passed. No paid continuity call was made.; A local red-to-blue source fixture recorded ticks [1,3,0,1]. The five-frame render decoded the same blue outgoing frame. Matching/mismatching action and intentional montage are covered by local fixtures.
- Root cause: Continuity samples used rounded prose times and direct source seeks. They could disagree with the final cut at fractional boundaries.
- Implementation: Use the renderer FPS, cumulative span rounding, and the same source normalization filters. A declared dissolve samples both sides of its overlap. Scope protections prevent changing mandatory intent during repair.
- Regression: `tests/test_creative_production.py`, `tests/test_creative_realization.py`, `rendering/tests/test_production_intent.py`
- Actual result: A local red-to-blue source fixture recorded ticks [1,3,0,1]. The five-frame render decoded the same blue outgoing frame. Matching/mismatching action and intentional montage are covered by local fixtures. Both continuity cases and the real-media transition regressions passed in the combined suite.
- Remaining: The contact sheet samples source frames before compositing. Real perceptual quality and whole-clip identity still require qualified evaluation.

### CR-024 — VERIFIED

Current source: `rendering/production_intent.py:9`. Implementation commit: `42528870292bbda17c43f9941d8a4da66a8d1842`.
- Reproduction: At d846cd2 compiler forced cuts, graphic generation was hardcoded and no source-bound subject/text obstruction gate existed.; Actual local media, hashes, decoded samples and intermediate rejected defects in agent_b_evidence/B3_RENDERING_QUALITY.json.
- Root cause: Hardcoded graphic generation was disconnected from selected bounded renderer primitives.
- Implementation: Bounded exact geometry/palette rectangle fades and UTF-8 glyph fades through existing renderer; real Gateway planner receives canvas/control schema; graphic stages render and run QC; unchanged asset reuse retained.
- Regression: `rendering/tests/test_production_intent.py`, `tests/test_production_rendering.py`, `tests/test_creative_production.py`
- Actual result: 307 combined passed (135.31s) at f323eb8; subsequent preservation 16 passed/105 deselected (9.10s) at d57d5fa; planner 9 passed/146 deselected (3.74s) at c2f192b; final Gateway-to-graphic 1 passed (1.44s) at 4252887. Zero failures/skips in these final runs.
- Remaining: Small explicit fade primitives only; unavailable instructions block, no default green-line substitution.

### CR-025 — VERIFIED

Current source: `creative/production.py:349`. Implementation commit: `67ec17a5af9a2c9356ee0ddcc9d51b3d3559a96c`.
- Reproduction: At parent 37dc004 production rejects every audio repair; renderer has no preserve_video_from argument. Deterministic regressions reproduced both before implementation.; Real local replacement and remix: 144 frames / 6 seconds, parent and child encoded-video stream hashes identical, parent snapshots and unrelated source hashes unchanged.
- Root cause: Audio repair had no executable operation; the visual production path rejected audio targets.
- Implementation: Typed all-shot audio scope routes to existing renderer audio mixer/loudness/QC with hash-bound parent timeline and video-packet copy. Immutable child records replacement/remix and preserves visual sources. Visual changes and parent-output aliases are rejected.
- Regression: `tests/test_creative_production.py`, `tests/test_production_rendering.py`
- Actual result: 241 passed in 188.84s; 0 failed/skipped/deselected. Includes real replacement, remix, silence removal, visual-change/hash/alias rejection and source preservation. Current combined integration follow-up: actual audio replacement and remix retain the coded video and pass technical QC.
- Remaining: Supports approved local soundtrack replacement/remix/removal. Local SFX-only repair and autonomous authorized audio selection remain separate work. Audio artistic quality not evaluated.

### CR-026 — VERIFIED

Current source: `creative/production.py:67`. Implementation commit: `8ec12735b99518defe416e196055edcdc26312ec`.
- Reproduction: Six deterministic regressions failed at 708d6c2 before the fix: requirement-cache collision, absent still evidence, sampled-range trim, lost parent metadata, mixed-target instruction leak and missing typed silence.; Real overlay repair: parent and child decoded with technical QC; 144 frames each; parent and child cut hashes differ; all approved photo/audio asset IDs and hashes unchanged.; Offline regressions exercise rejection of implicit whole-cut expansion and mandatory scoped preservation.; Offline regression reproduced overlay source-in drift from 0.75 s to 0 s with unchanged media bytes. The fix retains 0.75 s and submits no new generation requests.
- Root cause: A full_cut boolean on a non-full-cut target could expand its scope. Overlay repair could rerank a previously accepted source interval.
- Implementation: Reject mismatched full-cut flags and mutation of boundary requirements. Keep the accepted interval outside edit or regeneration scope and require evidence that it still contains the full action at delivery cadence.
- Regression: `tests/test_creative_production.py`, `tests/test_production_rendering.py`, `tests/test_hape_integration.py`
- Actual result: Offline regression reproduced overlay source-in drift from 0.75 s to 0 s with unchanged media bytes. The fix retains 0.75 s and submits no new generation requests. The final focused suite passed 9 tests, including real audio replacement and remix using explicit global soundtrack scope.
- Remaining: Live budget and provider authorization are separate gates. If newer evidence contradicts the old interval, an explicit edit is required.

### CR-027 — PARTIAL

Current source: `creative/experiments/hape_offline_e2e.py:29`. Implementation commit: `f69b65b7d70c28221faaaaabe3e7a1d5f39dd8ed`.
- Reproduction: CR-005 reproduced before the fix: preparation wrote reference URIs for creative/fixtures despite writing the bytes into a different requested directory.; Actual CLI dry-run wrote six enumerated requests, requiring shared keyframes before four matched motion requests.; Offline fake transport submitted six requests through one W1 Gateway and produced two actual 336-frame, 14-second, 640x360 local cuts. Shared anchor hashes were preserved.; Public OpenAPI schemas retrieved without authentication/inference; full-response hashes recorded in creative/fixtures/provider-schema-snapshot.json.; Offline rehearsals ran through local fixture generation and Core checks. The unpriced Stage 0 dry run reports 71 requests and no verified cost.; Offline HAPE fixture selected the scoped child under improved evidence and rolled back to the parent under regressed evidence. The fixture evaluator is scripted.
- Root cause: Manually authored concept and fake PASS only prove local edit.
- Implementation: Retain the genuine Stage 0 path with separate offline rehearsal, negative control and candidate qualification report. The CLI exposes opt-in structured HAPE for an ordinary brief and approved reference manifest. The offline comparison saves each candidate path and refuses an existing output directory.
- Regression: `tests/test_quality_pilot.py`, `tests/test_pilot_exposure.py`, `tests/test_hape_e2e.py`, `tests/test_execution_r2.py`
- Actual result: Offline rehearsals ran through local fixture generation and Core checks. The unpriced Stage 0 dry run reports 71 requests and no verified cost. Current CLI rendered a 14-second CC0 filmed reference with an authored score, and retained all four 12-second HAPE fixture candidates with AAC audio.
- Remaining: Real output quality and human review require a separately authorized test.

### CR-028 — VERIFIED

Current source: `creative/research.py:72`. Implementation commit: `e2140e8e68dd20f7e78ff87a602510dbe3dff437`.
- Reproduction: Three deterministic async planner regressions failed at ca676d6: configured approved catalog was ignored; unmatched and unavailable catalog content produced no explicit research limitations.; Bounded discovery, hash rejection, missing source classification and approval constraints passed offline.
- Root cause: No autonomous source discovery; only supplied sources.
- Implementation: Select from approved source metadata, verify hash/provenance and retain unavailable status when no source is admissible.
- Regression: `tests/test_creative_planning.py`, `tests/test_creative_production.py`
- Actual result: Bounded discovery, hash rejection, missing source classification and approval constraints passed offline.
- Remaining: Source catalogs and permissions are operator inputs. No brand approval is inferred.

### CR-029 — VERIFIED

Current source: `creative/research.py:22`. Implementation commit: `03a551107ceba002cae72e624a1698eb4c0146ab`.
- Reproduction: New deterministic regressions executed and failed before the behavior fix.
- Root cause: Inline supplied-source text lacked hash verification.
- Implementation: Require normalized UTF-8 text hashes; retain raw remote snapshot provenance before deterministic extraction.
- Regression: `tests/test_creative_production.py`
- Actual result: Merged W1 checkpoint bbfb5d2: 102 Python planning/production tests and 26 Node client/editor tests passed. Frontend f60a0e7: all 10 existing browser tests passed.
- Remaining: Approved source discovery is still bounded supplied-source collection, not autonomous discovery.

### CR-030 — PARTIAL

Current source: `creative/route_selection.py:68`. Implementation commit: `4be712cb62f50910536f37da4b3489c856295e56`.
- Reproduction: Existing paid fixtures reached generation without an approved capability table; new regression now proves zero submissions for a plan-only capability claim.; Synthetic conformance records prove action/reference/format/latency/cost selection, qualification tampering and configuration drift rejection. No real model qualification inferred.; Synthetic records route valid inputs and reject tampering, mismatched formats, insufficient capability, latency and stale price binding.
- Root cause: Static routes, no shot-aware route selection.
- Implementation: Consume hash-bound approved local qualification records tied to exact endpoint, arguments, stage, applicable action/camera and reference support.
- Regression: `tests/test_creative_production.py`
- Actual result: Synthetic records route valid inputs and reject tampering, mismatched formats, insufficient capability, latency and stale price binding.
- Remaining: No human-reviewed real s2/s3 qualifications or verified route prices are provided. Schema compliance is not capability evidence.

### CR-031 — BLOCKED

Current source: `creative/route_selection.py:118`. Implementation commit: `4be712cb62f50910536f37da4b3489c856295e56`.
- Reproduction: CR-005 reproduced before the fix: preparation wrote reference URIs for creative/fixtures despite writing the bytes into a different requested directory.; Actual CLI dry-run wrote six enumerated requests, requiring shared keyframes before four matched motion requests.; Offline fake transport submitted six requests through one W1 Gateway and produced two actual 336-frame, 14-second, 640x360 local cuts. Shared anchor hashes were preserved.; Public OpenAPI schemas retrieved without authentication/inference; full-response hashes recorded in creative/fixtures/provider-schema-snapshot.json.; Verified FLUX edit upper bound and priced evaluator topology are absent. Live admission remains blocked. Dry run and real local fake-transport rendering completed.; Synthetic prices admitted or blocked as expected. Unpriced Stage 0/1: 71/256 requests, USD bound unknown.
- Root cause: FLUX.2 Edit cost estimate undefined.
- Implementation: Validate evaluator pricing against authoritative fingerprint, bind generation to exact priced controls and reject incomplete or stale pricing. Stage 0 uses a single price snapshot.
- Regression: `tests/test_creative_production.py`, `tests/test_quality_pilot.py`
- Actual result: Synthetic prices admitted or blocked as expected. Unpriced Stage 0/1: 71/256 requests, USD bound unknown.
- Remaining: Account-verified FLUX, motion, VLM, OCR and upload amounts are absent. Positive upload prices require Gateway monetary accounting.

### REN-NEW-001 — VERIFIED

Current source: `rendering/probe_cache.py:1`. Implementation commit: `399d07d1251e8657b2b356426ecf91e0fbbb301d`.
- Reproduction: Consumed supplied implementations 1fd1e90135534d80152aeb12ed94c70ef1084ab9 and d64bb92570e02e622f828fe2fd0e9fdbfa28a088 through exact A integration checkpoint 5ac2da81992d779d6aedd462c46f76a379640f3c; original regressions retained, not reimplemented.
- Root cause: Original positional/lexical concept selection, fixed demo animatic and repeated source verification are addressed by the supplied isolated recovery implementation.
- Implementation: Reuse supplied bounded mechanism/visual-beat and advisory concept comparison; generic diagnostic Plan animatic through existing renderer; per-validation successful source probe/decode reuse with rehashed bytes and unchanged final QC.
- Regression: `tests/test_concept_selection.py`, `tests/test_creative_planning.py`, `tests/test_creative_production.py`, `tests/test_plan_animatic.py`, `rendering/tests/test_probe_cache_unit.py`, `rendering/tests/test_probe_cache_integration.py`, `rendering/tests/test_recovery.py`
- Actual result: Exact merged 399d07d: 203 passed in 29.99s; failed=0 skipped=0 deselected=0. Prior supplied A count of 176 is historical, not substituted for this run.
- Remaining: Diagnostic animatics do not realize production visuals/audio. Concept reviews are advisory, not independently measured originality. Source cache is scoped to one validation invocation; final output remains independently checked.

### REN-NEW-002 — VERIFIED

Current source: `rendering/probe.py:113`. Implementation commit: `7a60f8537ae9a8ae8ff5dc120844d6c1e4629082`.
- Reproduction: Nine deterministic pre-fix cases failed across these six IDs at source ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945; docs/recovery/agent_b_evidence/W0_RENDERER.json
- Root cause: Container duration was preferred even when audio outlasted the video stream.
- Implementation: Prefer actual video duration, stream duration ticks, then reliable frame-count/rate evidence; do not borrow audio length.
- Regression: `rendering/tests/test_recovery.py`
- Actual result: 37 focused unit tests passed; 22 local-media/production-format tests passed; complete owned suite at 7a60f8537ae9a8ae8ff5dc120844d6c1e4629082: 189 passed in 103.52s
- Remaining: No live-model quality claim. Other renderer observations retain separate statuses.

### REN-NEW-003 — VERIFIED

Current source: `rendering/probe.py:102`. Implementation commit: `7a60f8537ae9a8ae8ff5dc120844d6c1e4629082`.
- Reproduction: Nine deterministic pre-fix cases failed across these six IDs at source ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945; docs/recovery/agent_b_evidence/W0_RENDERER.json
- Root cause: Missing frame count was replaced by zero before still classification.
- Implementation: Unknown stays None; image container or an observed one-frame still codec is needed.
- Regression: `rendering/tests/test_recovery.py`
- Actual result: 37 focused unit tests passed; 22 local-media/production-format tests passed; complete owned suite at 7a60f8537ae9a8ae8ff5dc120844d6c1e4629082: 189 passed in 103.52s
- Remaining: No live-model quality claim. Other renderer observations retain separate statuses.

### REN-NEW-004 — VERIFIED

Current source: `rendering/render.py:92`. Implementation commit: `7a60f8537ae9a8ae8ff5dc120844d6c1e4629082`.
- Reproduction: Nine deterministic pre-fix cases failed across these six IDs at source ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945; docs/recovery/agent_b_evidence/W0_RENDERER.json
- Root cause: Encoder unconditionally added two cloned frames beyond the declared freeze tail.
- Implementation: Emit tpad only for the exact declared nonzero freeze tail; strict short video remains blocked.
- Regression: `rendering/tests/test_recovery.py`
- Actual result: 37 focused unit tests passed; 22 local-media/production-format tests passed; complete owned suite at 7a60f8537ae9a8ae8ff5dc120844d6c1e4629082: 189 passed in 103.52s
- Remaining: No live-model quality claim. Other renderer observations retain separate statuses.

### REN-NEW-005 — VERIFIED

Current source: `rendering/color.py:7`. Implementation commit: `0ac54b3d1ce7a2b2a8d66d0de69d80c161856065`.
- Reproduction: At 535abba, tagged BT.2020/PQ policy fixture rendered without error (expected block regression failed). Fixture is synthetic pixels with HDR tags, not a true HDR content benchmark.
- Root cause: Input primaries/transfer/range were discarded; output BT.709 tags/scaler matrix did not establish compatible input handling.
- Implementation: Retain actual ffprobe color tags; explicit source matrix/range and full primaries/transfer conversion for supported tagged SDR. Unsupported HDR/wide-gamut/transfer profiles blocked in media inspection and renderer. Untagged SDR assumptions recorded as warnings.
- Regression: `rendering/tests/test_recovery.py`, `tests/test_creative_pilot.py`
- Actual result: Final combined production/I-O/pilot/render suite: 210 passed in 207.94s; failed=0 skipped=0 deselected=0. Actual SDR 601 render has BT.709 output and explicit colorspace filter; tagged HDR stopped before encoding.
- Remaining: No HDR tone mapping, ICC verification or artistic grading. Untagged sources remain assumed SDR, explicitly warned. Tagged sRGB transfer currently unsupported.

### REN-NEW-006 — VERIFIED

Current source: `rendering/production_intent.py:39`. Implementation commit: `42528870292bbda17c43f9941d8a4da66a8d1842`.
- Reproduction: At d846cd2 compiler forced cuts, graphic generation was hardcoded and no source-bound subject/text obstruction gate existed.; Actual local media, hashes, decoded samples and intermediate rejected defects in agent_b_evidence/B3_RENDERING_QUALITY.json.
- Root cause: Compiler forced cuts without overlap semantics.
- Implementation: Explicit cut/dissolve integer timing; real outgoing video handles require hash-bound usable intervals; nominal shot starts/text/audio/total frames preserved without cloning.
- Regression: `rendering/tests/test_production_intent.py`, `tests/test_production_rendering.py`, `tests/test_creative_production.py`
- Actual result: 307 combined passed (135.31s) at f323eb8; subsequent preservation 16 passed/105 deselected (9.10s) at d57d5fa; planner 9 passed/146 deselected (3.74s) at c2f192b; final Gateway-to-graphic 1 passed (1.44s) at 4252887. Zero failures/skips in these final runs.
- Remaining: Cuts and <=1s dissolves only; verified usable source handles required. Artistic suitability remains unevaluated.

### REN-NEW-007 — VERIFIED

Current source: `rendering/timeline.py:381`. Implementation commit: `f7ac20c62f64933b470c1c769b81be8e68096124`.
- Reproduction: Two failing-before cases at 7e90778: timed SFX/ambience tracks compiled to an empty list; actual three-second render had no audio stream despite explicit tracks.
- Root cause: Renderer audio compiler accepted only music/voiceover and merely warned about other roles.
- Implementation: Compile explicit timed SFX/ambience into existing mixer with exact source/timeline ticks, optional explicit loops/fades/gain, source availability checks and bounded track counts. Music ducking still derives only from voiceover. Actual mixed clock and normalization are sample-bounded.
- Regression: `rendering/tests/test_recovery.py`, `rendering/tests/test_command.py`, `rendering/tests/test_integration.py`, `tests/test_production_rendering.py`
- Actual result: Final full renderer/production suite 206 passed in 150.64s; failed=0 skipped=0 deselected=0. Actual 72-frame / 3s mix, effect timing measured in 100ms spectral windows, looped ambience measured, source hashes unchanged.
- Remaining: Renderer supports explicit tracks, not autonomous sound design. Creative soundtrack repair rejects a multi-track parent until exact source-layer repair binding exists. No listening/artistic sound-quality assessment.

### REN-NEW-008 — VERIFIED

Current source: `rendering/typography.py:246`. Implementation commit: `7a016b6b1985447dd300484337ef3fcc978bd61d`.
- Reproduction: Actual local 320x180/12fps render at 8225913: simultaneous centered headings incorrectly returned technical_pass=True (1 failed / 2 controls passed).
- Root cause: Only individual title-safe overflow was checked; concurrent text-box intersections were ignored.
- Implementation: Intersect measured padded text boxes only over overlapping exact output ticks. QC fails unintended collisions. Both layers must explicitly allow overlap with recorded reasons; controls allow separate timing and touching boundaries.
- Regression: `tests/test_production_rendering.py`, `rendering/tests/test_recovery.py`
- Actual result: 105 passed in 162.63s; failed=0 skipped=0 deselected=0. Actual 12-frame collision/intentional/sequential renders measured and hashed.
- Remaining: Checks renderer-created text boxes, not lettering baked into source footage or protected subject/logo visibility (REN-NEW-009). Does not measure aesthetic readability.

### REN-NEW-009 — PARTIAL

Current source: `rendering/production_intent.py:69`. Implementation commit: `c6ce8cbbbfa300f6d5962e2f28f8d192e61d9e7e`.
- Reproduction: At d846cd2 compiler forced cuts, graphic generation was hardcoded and no source-bound subject/text obstruction gate existed.; Actual local media, hashes, decoded samples and intermediate rejected defects in agent_b_evidence/B3_RENDERING_QUALITY.json.; Measured a 90-degree display matrix on an actual MP4. Before the fix, the renderer completed despite the unsupported protected box. The fixed renderer refuses it before generation of the final cut.
- Root cause: Source boxes use coded-pixel geometry. Rotation, display matrices and non-square pixels can invalidate that mapping.
- Implementation: Probe and reject unsupported display geometry for source-bound protected regions. Retain existing whole-interval, hash, crop and caption occlusion checks.
- Regression: `rendering/tests/test_production_intent.py`
- Actual result: Measured a 90-degree display matrix on an actual MP4. Before the fix, the renderer completed despite the unsupported protected box. The fixed renderer refuses it before generation of the final cut.
- Remaining: A normalized source needs a new hash-bound protected-region report. Automatic generated-subject localization and intentional obstruction authoring remain unavailable.

### REN-NEW-010 — VERIFIED

Current source: `rendering/timeline.py:202`. Implementation commit: `7a60f8537ae9a8ae8ff5dc120844d6c1e4629082`.
- Reproduction: Nine deterministic pre-fix cases failed across these six IDs at source ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945; docs/recovery/agent_b_evidence/W0_RENDERER.json
- Root cause: Independent shot rounding accumulated duration error: ten 0.15s shots at 24fps became 40 instead of 36 frames.
- Implementation: Quantize cumulative boundaries and absolute overlay times to the same frame grid.
- Regression: `rendering/tests/test_recovery.py`
- Actual result: 37 focused unit tests passed; 22 local-media/production-format tests passed; complete owned suite at 7a60f8537ae9a8ae8ff5dc120844d6c1e4629082: 189 passed in 103.52s
- Remaining: No live-model quality claim. Other renderer observations retain separate statuses.

### REN-NEW-011 — VERIFIED

Current source: `rendering/qc.py:45`. Implementation commit: `7a60f8537ae9a8ae8ff5dc120844d6c1e4629082`.
- Reproduction: Nine deterministic pre-fix cases failed across these six IDs at source ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945; docs/recovery/agent_b_evidence/W0_RENDERER.json
- Root cause: Signal output was parsed without checking FFmpeg exit status or complete audio measurement output.
- Implementation: Reject failed or incomplete signal measurement before returning QC evidence.
- Regression: `rendering/tests/test_recovery.py`
- Actual result: 37 focused unit tests passed; 22 local-media/production-format tests passed; complete owned suite at 7a60f8537ae9a8ae8ff5dc120844d6c1e4629082: 189 passed in 103.52s
- Remaining: No live-model quality claim. Other renderer observations retain separate statuses.

### REN-NEW-012 — VERIFIED

Current source: `rendering/trace.py:44`. Implementation commit: `7a60f8537ae9a8ae8ff5dc120844d6c1e4629082`.
- Reproduction: Nine deterministic pre-fix cases failed across these six IDs at source ac69a8f7ce4b4ec519b8b5ae00f0dbe5ec29e945; docs/recovery/agent_b_evidence/W0_RENDERER.json
- Root cause: A truthiness check interpreted timeout zero as no deadline; nonfinite values were accepted.
- Implementation: Distinguish None from zero, reject nonfinite/negative values, and refuse exhausted operation allowance.
- Regression: `rendering/tests/test_recovery.py`
- Actual result: 37 focused unit tests passed; 22 local-media/production-format tests passed; complete owned suite at 7a60f8537ae9a8ae8ff5dc120844d6c1e4629082: 189 passed in 103.52s Shared Core deadline/process-tree integration: 98 passed in 131.08s.
- Remaining: No live-model quality claim. Other renderer observations retain separate statuses.

### REN-NEW-013 — VERIFIED

Current source: `rendering/batch.py:90`. Implementation commit: `0ac54b3d1ce7a2b2a8d66d0de69d80c161856065`.
- Reproduction: Two real batch fixtures failed at 535abba: relative and environment-bound font paths were passed unchanged to profile resolution. Starter jobs also hardcoded K: and Windows font paths.
- Root cause: Only storyboard/assets/output paths were rebased; typography font was treated as a host-cwd path.
- Implementation: Rebase font against jobs directory and expand explicit env variables without mutating supplied jobs. Unset variable yields clear configuration error. Starter jobs use UNFLAT_STARTER_ROOT and UNFLAT_RENDER_FONT.
- Regression: `rendering/tests/test_recovery.py`, `rendering/tests/test_batch.py`
- Actual result: Final combined 210 passed in 207.94s, including actual 12-frame renders through relative and env font settings and unset-variable rejection.
- Remaining: Historical starter assets must be supplied; no regeneration or relocation assumed. Actual execution tested on Windows, not claimed on Linux/macOS.

### BE-040 — VERIFIED

Current source: `backend/client.js:43`. Implementation commit: `1149cd480e2ea74400de9eb1e60c69ef40ded323`.
- Reproduction: Four new deterministic fake-fetch regressions failed at c5c63ca: ignored wait deadline, ignored resume cursor, swallowed cancel error and unbounded request.
- Root cause: Unbounded polling/request lifecycle, local cursor reset to zero and a catch that discarded cancellation errors.
- Implementation: Bounded HTTP and absolute polling allowances, abortable polling delay, validated resume cursor, recoverable job/cursor errors and independently bounded cancellation outcomes. Acknowledgement remains remoteState=NOT_VERIFIED.
- Regression: `backend/tests/client.test.mjs`
- Actual result: 33 Node client/editor contract/state tests passed; 9 are client tests.
- Remaining: Caller/UI must retain jobId and cursor to resume. This package does not provide durable server sessions or W6 production streaming.

### BE-041 — VERIFIED

Current source: `backend/client.js:50`. Implementation commit: `1149cd480e2ea74400de9eb1e60c69ef40ded323`.
- Reproduction: Four new deterministic fake-fetch regressions failed at c5c63ca: ignored wait deadline, ignored resume cursor, swallowed cancel error and unbounded request.
- Root cause: Unbounded polling/request lifecycle, local cursor reset to zero and a catch that discarded cancellation errors.
- Implementation: Bounded HTTP and absolute polling allowances, abortable polling delay, validated resume cursor, recoverable job/cursor errors and independently bounded cancellation outcomes. Acknowledgement remains remoteState=NOT_VERIFIED.
- Regression: `backend/tests/client.test.mjs`
- Actual result: 33 Node client/editor contract/state tests passed; 9 are client tests.
- Remaining: Caller/UI must retain jobId and cursor to resume. This package does not provide durable server sessions or W6 production streaming.

### BE-042 — VERIFIED

Current source: `backend/client.js:44`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test.
- Root cause: Retrying createCreator makes new project and random idempotency key.
- Implementation: Stable operation identity and acknowledged cursors survive client reconstruction. Lost project responses reconcile before retry. Job requests reuse their idempotency key.
- Regression: `backend/tests/client.test.mjs`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test.
- Remaining: Ambiguous individual uploads stop for reconciliation.

### BE-043 — PARTIAL

Current source: `backend/client.js:60`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Preview entire video in browser memory.
- Implementation: Scoped asset URLs and same-origin Range streaming replace full preview Blob downloads.
- Regression: `backend/tests/client.test.mjs`, `frontend/tests/browser/backend.spec.js`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Actual Range bytes and local playback verified. Large-preview browser memory was not measured.

### FE-001 — VERIFIED

Current source: `frontend/src/product.js:94`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: creator defaults null; no automatic BackendClient binding.
- Implementation: Normal entry checks Backend health and connects the same-origin creator.
- Regression: `frontend/tests/browser/backend.spec.js`
- Actual result: Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Local fixture exercises the real Backend lifecycle.

### FE-002 — PARTIAL

Current source: `frontend/src/backend-session.js:53`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Edge suite 15 passed at the Studio source checkpoint. Combined Node suite 78 passed, including the local Backend protocol test.
- Root cause: Without timeline opens only flattened video.
- Implementation: Import the compiled timeline and registered assets, retaining measurable tracks and exact source references.
- Regression: `frontend/tests/browser/backend.spec.js`, `frontend/tests/backend-session.test.mjs`
- Actual result: Combined Edge suite 15 passed at the Studio source checkpoint. Combined Node suite 78 passed, including the local Backend protocol test.
- Remaining: Server semantic layers still need a registered source-bound package.

### FE-003 — PARTIAL

Current source: `frontend/src/backend-session.js:29`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: No final Core acceptance check.
- Implementation: Show accepted, rejected, unknown and degraded states separately from execution completion.
- Regression: `frontend/tests/backend-session.test.mjs`, `frontend/tests/browser/backend.spec.js`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Rejected diagnostics tested as data. A rejected real Core run was not rendered in the browser fixture.

### FE-004 — PARTIAL

Current source: `frontend/src/product.js:31`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test.
- Root cause: No AbortController or cancel UI.
- Implementation: Expose cancellation and carry the AbortSignal through the client.
- Regression: `backend/tests/client.test.mjs`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test.
- Remaining: Client distinguishes request acknowledgement from terminal state. Automatic terminal confirmation remains open.

### FE-005 — PARTIAL

Current source: `frontend/src/backend-session.js:6`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Generic error hides actual blocker.
- Implementation: Map known codes to safe messages and append only validated opaque identifiers.
- Regression: `frontend/tests/backend-session.test.mjs`, `frontend/tests/browser/product.spec.js`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Complete coverage of all Core quality and route errors is not established.

### FE-006 — PARTIAL

Current source: `frontend/src/product.js:44`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: dispose not guaranteed if editor open fails.
- Implementation: Release creator-owned resources in finally. Connected streams use scoped URLs.
- Regression: `frontend/tests/browser/backend.spec.js`
- Actual result: Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Custom creator Blob ownership failure and active-media lifetime are not independently covered.

### FE-007 — PARTIAL

Current source: `frontend/src/reference-draft.js:15`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Draft loses attachments; storage failures ignored.
- Implementation: Persist real attachment Files with IndexedDB and surface persistence failure.
- Regression: `frontend/tests/browser/backend.spec.js`
- Actual result: Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Reload recovery verified. Browser quota exhaustion was not directly injected.

### FE-008 — VERIFIED

Current source: `frontend/src/product.js:86`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Per-file size/extension only.
- Implementation: Reject aggregate limits before admission and the request transport.
- Regression: `backend/tests/client.test.mjs`, `frontend/tests/browser/backend.spec.js`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Test transport uses authored local fixtures.

### FE-009 — DEFERRED

Current source: `frontend/src/contracts.js:30`. Implementation commit: `not implemented`.
- Reproduction: Stable Agent A Core report publishing and frontend EvaluationReport display remain incomplete. Evaluator migration is excluded from this assignment.
- Root cause: Audit hypothesis; not yet independently verified at W0
- Implementation: none
- Regression: No current regression.
- Actual result: Checkpoint inspection confirmed the cited behavior or missing dependency. Original acceptance criterion has no passing regression in this checkpoint.
- Remaining: Stable Agent A Core report publishing and frontend EvaluationReport display remain incomplete. Evaluator migration is excluded from this assignment.

### FE-010 — DEFERRED

Current source: `frontend/src/contracts.js:103`. Implementation commit: `not implemented`.
- Reproduction: Rendered production timelines bind the registered video hash. Full evaluator subject/plan/fingerprint contract remains open. Evaluator migration remains an owner dependency.
- Root cause: Audit hypothesis; not yet independently verified at W0
- Implementation: none
- Regression: No current regression.
- Actual result: Checkpoint inspection confirmed the cited behavior or missing dependency. Original acceptance criterion has no passing regression in this checkpoint.
- Remaining: Rendered production timelines bind the registered video hash. Full evaluator subject/plan/fingerprint contract remains open. Evaluator migration remains an owner dependency.

### FE-011 — VERIFIED

Current source: `frontend/src/contracts.js:97`. Implementation commit: `f60a0e726c991cfed1cc9be60dee5e855d8555b0`.
- Reproduction: New deterministic regressions executed and failed before the behavior fix.
- Root cause: Nonfinite, zero-denominator and unbounded frame rates entered imported timelines.
- Implementation: Validate finite rational or numeric frame rates from 1 through 120.
- Regression: `frontend/tests/contracts.test.mjs`
- Actual result: Merged W1 checkpoint bbfb5d2: 102 Python planning/production tests and 26 Node client/editor tests passed. Frontend f60a0e7: all 10 existing browser tests passed.
- Remaining: Canonical Backend graph integration awaits Agent A W6.

### FE-012 — PARTIAL

Current source: `frontend/src/editor-import.js:8`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test.
- Root cause: Basename fallback not content identity.
- Implementation: Bind production timeline assets by exact ID and hash. Label legacy unique-hash fallback.
- Regression: `frontend/tests/backend-session.test.mjs`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test.
- Remaining: Legacy trace-only file lookup has separate basename compatibility.

### FE-013 — VERIFIED

Current source: `frontend/src/contracts.js:13`. Implementation commit: `f60a0e726c991cfed1cc9be60dee5e855d8555b0`.
- Reproduction: New deterministic regressions executed and failed before the behavior fix.
- Root cause: Duplicate identified artifacts silently replaced immutable evidence and shared caller objects.
- Implementation: Snapshot and deep-freeze imports; reject conflicting same-ID content atomically; preserve explicit report revisions.
- Regression: `frontend/tests/contracts.test.mjs`
- Actual result: Merged W1 checkpoint bbfb5d2: 102 Python planning/production tests and 26 Node client/editor tests passed. Frontend f60a0e7: all 10 existing browser tests passed.
- Remaining: Legacy reports without explicit report IDs use candidate identity; revisions require new report IDs.

### FE-014 — PARTIAL

Current source: `frontend/src/editor-state.js:21`. Implementation commit: `44256b0dc87343de7e760ce20c7e0c92462cd28e`.
- Reproduction: At d289f40 eleven graph conformance cases failed: missing transform fields/IDs, malformed IDs, nonboolean flags, incompatible kind, oversized transform, absent source audio and orphan mask were accepted.
- Root cause: Partial object-value checks did not require typed fields or source-kind/parent invariants; not every history commit validated; raw identifiers were interpolated into HTML attributes.
- Implementation: Strict existing-graph validation, safe integer/source interval bounds, explicit audio-from-video compatibility and parent/source relations; central commitValidated preserves history on rejection; HTML identifier attributes escaped.
- Regression: `frontend/tests/editor-state.test.mjs`, `frontend/tests/browser/editor.spec.js`, `frontend/tests/fixtures/editor-validation-cases.json`
- Actual result: 55 frontend/client Node tests passed, 0 failed/skipped. Exact 44256b0: 13 actual Edge browser tests passed in 1.0m, 0 failed/skipped. Earlier exact b8f6294 browser run: 13 passed in 45.9s.
- Remaining: PARTIAL: complete stale-mask source-hash/coverage checks and A-owned Backend schema mirror remain outstanding.

### FE-015 — PARTIAL

Current source: `frontend/src/editor-state.js:21`. Implementation commit: `44256b0dc87343de7e760ce20c7e0c92462cd28e`.
- Reproduction: At d289f40 eleven graph conformance cases failed: missing transform fields/IDs, malformed IDs, nonboolean flags, incompatible kind, oversized transform, absent source audio and orphan mask were accepted.
- Root cause: Partial object-value checks did not require typed fields or source-kind/parent invariants; not every history commit validated; raw identifiers were interpolated into HTML attributes.
- Implementation: Strict existing-graph validation, safe integer/source interval bounds, explicit audio-from-video compatibility and parent/source relations; central commitValidated preserves history on rejection; HTML identifier attributes escaped.
- Regression: `frontend/tests/editor-state.test.mjs`, `frontend/tests/browser/editor.spec.js`, `frontend/tests/fixtures/editor-validation-cases.json`
- Actual result: 55 frontend/client Node tests passed, 0 failed/skipped. Exact 44256b0: 13 actual Edge browser tests passed in 1.0m, 0 failed/skipped. Earlier exact b8f6294 browser run: 13 passed in 45.9s.
- Remaining: PARTIAL: frontend validation and conformance fixtures published; Backend mirror is Agent A-owned and not yet consumed.

### FE-016 — VERIFIED

Current source: `frontend/src/editor-state.js:21`. Implementation commit: `44256b0dc87343de7e760ce20c7e0c92462cd28e`.
- Reproduction: At d289f40 eleven graph conformance cases failed: missing transform fields/IDs, malformed IDs, nonboolean flags, incompatible kind, oversized transform, absent source audio and orphan mask were accepted.
- Root cause: Partial object-value checks did not require typed fields or source-kind/parent invariants; not every history commit validated; raw identifiers were interpolated into HTML attributes.
- Implementation: Strict existing-graph validation, safe integer/source interval bounds, explicit audio-from-video compatibility and parent/source relations; central commitValidated preserves history on rejection; HTML identifier attributes escaped.
- Regression: `frontend/tests/editor-state.test.mjs`, `frontend/tests/browser/editor.spec.js`, `frontend/tests/fixtures/editor-validation-cases.json`
- Actual result: 55 frontend/client Node tests passed, 0 failed/skipped. Exact 44256b0: 13 actual Edge browser tests passed in 1.0m, 0 failed/skipped. Earlier exact b8f6294 browser run: 13 passed in 45.9s.
- Remaining: Frontend boundary verified; Backend mirror/integration and native compositor remain separate requirements. No full G7 readiness claim.

### FE-017 — PARTIAL

Current source: `frontend/src/editor-state.js:57`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test.
- Root cause: Trim ignores allowed loop/hold semantics.
- Implementation: Use explicit source and timeline ceilings for stills, loops and declared holds.
- Regression: `frontend/tests/editor-state.test.mjs`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test.
- Remaining: An explicit held interval has not been exhaustively verified under every trim gesture.

### FE-018 — VERIFIED

Current source: `frontend/src/editor-state.js:21`. Implementation commit: `44256b0dc87343de7e760ce20c7e0c92462cd28e`.
- Reproduction: At d289f40 eleven graph conformance cases failed: missing transform fields/IDs, malformed IDs, nonboolean flags, incompatible kind, oversized transform, absent source audio and orphan mask were accepted.
- Root cause: Partial object-value checks did not require typed fields or source-kind/parent invariants; not every history commit validated; raw identifiers were interpolated into HTML attributes.
- Implementation: Strict existing-graph validation, safe integer/source interval bounds, explicit audio-from-video compatibility and parent/source relations; central commitValidated preserves history on rejection; HTML identifier attributes escaped.
- Regression: `frontend/tests/editor-state.test.mjs`, `frontend/tests/browser/editor.spec.js`, `frontend/tests/fixtures/editor-validation-cases.json`
- Actual result: 55 frontend/client Node tests passed, 0 failed/skipped. Exact 44256b0: 13 actual Edge browser tests passed in 1.0m, 0 failed/skipped. Earlier exact b8f6294 browser run: 13 passed in 45.9s.
- Remaining: Frontend boundary verified; Backend mirror/integration and native compositor remain separate requirements. No full G7 readiness claim.

### FE-019 — PARTIAL

Current source: `frontend/src/backend-session.js:103`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Undo/redo memory-only full snapshots.
- Implementation: Persist immutable versions once a validated edit commits.
- Regression: `frontend/tests/browser/backend.spec.js`, `frontend/tests/backend-session.test.mjs`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Server version restore works through the saved pointer. Undo history across reload is not reconstructed.

### FE-020 — VERIFIED

Current source: `frontend/src/editor-import.js:9`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test.
- Root cause: Two assets same hash cause ambiguous match.
- Implementation: Resolve exact registered identities even when bytes are equal. Reject conflicting hashes.
- Regression: `frontend/tests/backend-session.test.mjs`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test.
- Remaining: Legacy-only fallback is labeled.

### FE-021 — PARTIAL

Current source: `frontend/src/editor-import.js:5`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Incomplete timeline projection.
- Implementation: Import actual trims, fit, backgrounds, opacity fades, measured type layout and authored graphics.
- Regression: `frontend/tests/editor-state.test.mjs`, `frontend/tests/backend-session.test.mjs`, `frontend/tests/browser/backend.spec.js`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Full crosswalk for all production fields and exact dissolve parity are not certified.

### FE-022 — BLOCKED

Current source: `frontend/src/editor-import.js:34`. Implementation commit: `not implemented`.
- Reproduction: Positive gain remains blocked by the published Python editor schema and needs a shared gain contract before parity can be claimed.
- Root cause: Audit hypothesis; not yet independently verified at W0
- Implementation: none
- Regression: No current regression.
- Actual result: Checkpoint inspection confirmed the cited behavior or missing dependency. Original acceptance criterion has no passing regression in this checkpoint.
- Remaining: Positive gain remains blocked by the published Python editor schema and needs a shared gain contract before parity can be claimed.

### FE-023 — PARTIAL

Current source: `rendering/editor_adapter.py:16`. Implementation commit: `9b1e76c9fdd54e752acebcdaa4610d9d692fcc35`.
- Reproduction: At 4e5a548 rendering/editor_adapter.py was absent and A2 native export capability could not be qualified.; New native test initially detected frame-zero missing source pixels; corrected zero-based overlay intervals without padding.
- Root cause: Canonical editor graph had no server compositor implementation; legacy browser frames were the only editor export path.
- Implementation: Native immutable editor graph compiles through the existing renderer, returns full hash-bound QC and pending Core acceptance. Actual source frames/audio, graph/source preservation and cancellation verified.
- Regression: `rendering/tests/test_editor_adapter.py`
- Actual result: Native combined: 116 passed, 0 failed/skipped/deselected in 171.82s; actual Backend worker export and file-bound QC. Focused corrected 22 passed in 7.59s.
- Remaining: Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance.

### FE-024 — VERIFIED

Current source: `frontend/src/editor-scene.js:101`. Implementation commit: `adac972e52e511a492fdf34f3d624ebd801c8e7e`.
- Reproduction: Pre-fix deterministic regressions reproduced mask clamping, retained rejected image promises, cache growth, leaked canvas save state and an old async frame painting over a new playhead.; The first canvas-error fixture lacked pause(); corrected the fixture and independently reproduced leaked save depth before changing production behavior.
- Root cause: Mask indexes were clamped, caches had no eviction, context restore was not in finally and asynchronous draws lacked generation guards.
- Implementation: Exact available source-time masks only; bounded count/estimated decoded-byte LRU caches with failed-promise eviction; load asynchronously before canvas save and restore in finally; abandon stale draws before painting.
- Regression: `frontend/tests/editor-scene.test.mjs`, `frontend/tests/browser/editor.spec.js`
- Actual result: 40 Node client/editor tests passed; exact adac972 browser suite 10 passed in 34.7s.
- Remaining: Cache byte accounting estimates RGBA payload and excludes browser decoder overhead; per-source admission limits remain FE-008.

### FE-025 — PARTIAL

Current source: `frontend/src/editor-scene.js:13`. Implementation commit: `c395cf37417fbc58250376436c1b2c9a11700256`.
- Reproduction: Manual semantic preview still allocates buffers per layer. Throughput and limits remain unverified.
- Root cause: Every mask paint rebuilt canvas buffers and reconverted the entire mask, including repeated seek to the same frame.
- Implementation: Use byte/count-bounded prepared alpha masks and one reusable cutout surface. Hit testing uses the same prepared alpha.
- Regression: `frontend/tests/editor-scene.test.mjs`, `frontend/tests/browser/editor.spec.js`
- Actual result: 79 Node tests and 15 Edge tests passed. Cache eviction and real decoded semantic export both verified.
- Remaining: No representative production playback throughput benchmark or GPU acceleration was executed.

### FE-026 — VERIFIED

Current source: `frontend/src/editor-scene.js:17`. Implementation commit: `adac972e52e511a492fdf34f3d624ebd801c8e7e`.
- Reproduction: Pre-fix deterministic regressions reproduced mask clamping, retained rejected image promises, cache growth, leaked canvas save state and an old async frame painting over a new playhead.; The first canvas-error fixture lacked pause(); corrected the fixture and independently reproduced leaked save depth before changing production behavior.
- Root cause: Mask indexes were clamped, caches had no eviction, context restore was not in finally and asynchronous draws lacked generation guards.
- Implementation: Exact available source-time masks only; bounded count/estimated decoded-byte LRU caches with failed-promise eviction; load asynchronously before canvas save and restore in finally; abandon stale draws before painting.
- Regression: `frontend/tests/editor-scene.test.mjs`, `frontend/tests/browser/editor.spec.js`
- Actual result: 40 Node client/editor tests passed; exact adac972 browser suite 10 passed in 34.7s.
- Remaining: Cache byte accounting estimates RGBA payload and excludes browser decoder overhead; per-source admission limits remain FE-008.

### FE-027 — PARTIAL

Current source: `frontend/src/editor-state.js:4`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint. Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Root cause: Preview honors loop but exact export time mapping differs.
- Implementation: Use one frame mapper for browser preview and manual export. Native renderer independently verifies real loop frames.
- Regression: `frontend/tests/backend-session.test.mjs`, `frontend/tests/browser/editor.spec.js`, `rendering/tests/test_editor_adapter.py`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint. Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Remaining: Native export rejects declared frozen padding. Exhaustive rational-rate parity remains open.

### FE-028 — PARTIAL

Current source: `frontend/src/editor-scene.js:51`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: play().catch swallows failures.
- Implementation: Report playback errors and prevent obsolete async playback from starting after pause.
- Regression: `frontend/tests/browser/editor.spec.js`
- Actual result: Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: A browser decode/autoplay rejection was not independently injected.

### FE-029 — PARTIAL

Current source: `rendering/editor_adapter.py:16`. Implementation commit: `9b1e76c9fdd54e752acebcdaa4610d9d692fcc35`.
- Reproduction: At 4e5a548 rendering/editor_adapter.py was absent and A2 native export capability could not be qualified.; New native test initially detected frame-zero missing source pixels; corrected zero-based overlay intervals without padding.
- Root cause: Canonical editor graph had no server compositor implementation; legacy browser frames were the only editor export path.
- Implementation: Native immutable editor graph compiles through the existing renderer, returns full hash-bound QC and pending Core acceptance. Actual source frames/audio, graph/source preservation and cancellation verified.
- Regression: `rendering/tests/test_editor_adapter.py`
- Actual result: Native combined: 116 passed, 0 failed/skipped/deselected in 171.82s; actual Backend worker export and file-bound QC. Focused corrected 22 passed in 7.59s.
- Remaining: Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance.

### FE-030 — VERIFIED

Current source: `frontend/src/editor-scene.js:83`. Implementation commit: `adac972e52e511a492fdf34f3d624ebd801c8e7e`.
- Reproduction: Pre-fix deterministic regressions reproduced mask clamping, retained rejected image promises, cache growth, leaked canvas save state and an old async frame painting over a new playhead.; The first canvas-error fixture lacked pause(); corrected the fixture and independently reproduced leaked save depth before changing production behavior.
- Root cause: Mask indexes were clamped, caches had no eviction, context restore was not in finally and asynchronous draws lacked generation guards.
- Implementation: Exact available source-time masks only; bounded count/estimated decoded-byte LRU caches with failed-promise eviction; load asynchronously before canvas save and restore in finally; abandon stale draws before painting.
- Regression: `frontend/tests/editor-scene.test.mjs`, `frontend/tests/browser/editor.spec.js`
- Actual result: 40 Node client/editor tests passed; exact adac972 browser suite 10 passed in 34.7s.
- Remaining: Cache byte accounting estimates RGBA payload and excludes browser decoder overhead; per-source admission limits remain FE-008.

### FE-031 — VERIFIED

Current source: `frontend/src/backend-session.js:109`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: localStorage only, no server versions.
- Implementation: Serialize canonical graph saves against immutable base versions and retain edits on conflicts.
- Regression: `frontend/tests/backend-session.test.mjs`, `frontend/tests/browser/backend.spec.js`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Conflict test uses an explicit contract mock. Actual version save and reload use Backend.

### FE-032 — VERIFIED

Current source: `frontend/src/editor.js:18`. Implementation commit: `44256b0dc87343de7e760ce20c7e0c92462cd28e`.
- Reproduction: At d289f40 eleven graph conformance cases failed: missing transform fields/IDs, malformed IDs, nonboolean flags, incompatible kind, oversized transform, absent source audio and orphan mask were accepted.
- Root cause: Partial object-value checks did not require typed fields or source-kind/parent invariants; not every history commit validated; raw identifiers were interpolated into HTML attributes.
- Implementation: Strict existing-graph validation, safe integer/source interval bounds, explicit audio-from-video compatibility and parent/source relations; central commitValidated preserves history on rejection; HTML identifier attributes escaped.
- Regression: `frontend/tests/editor-state.test.mjs`, `frontend/tests/browser/editor.spec.js`, `frontend/tests/fixtures/editor-validation-cases.json`
- Actual result: 55 frontend/client Node tests passed, 0 failed/skipped. Exact 44256b0: 13 actual Edge browser tests passed in 1.0m, 0 failed/skipped. Earlier exact b8f6294 browser run: 13 passed in 45.9s.
- Remaining: Frontend boundary verified; Backend mirror/integration and native compositor remain separate requirements. No full G7 readiness claim.

### FE-033 — BLOCKED

Current source: `frontend/src/editor.js:90`. Implementation commit: `not implemented`.
- Reproduction: Agent A job API currently admits generate, ingest, decompose and export. No typed scoped semantic repair job is exposed.
- Root cause: Audit hypothesis; not yet independently verified at W0
- Implementation: none
- Regression: No current regression.
- Actual result: Checkpoint inspection confirmed the cited behavior or missing dependency. Original acceptance criterion has no passing regression in this checkpoint.
- Remaining: Agent A job API currently admits generate, ingest, decompose and export. No typed scoped semantic repair job is exposed.

### FE-034 — VERIFIED

Current source: `frontend/src/editor-state.js:41`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test.
- Root cause: Parent deletion may delete locked child masks.
- Implementation: Reject deleting a group when any affected layer is locked.
- Regression: `frontend/tests/editor-state.test.mjs`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test.
- Remaining: Applies to linked original audio and attached masks.

### FE-035 — VERIFIED

Current source: `frontend/src/editor-state.js:34`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Original audio not linked to video.
- Implementation: Link exact source and timing pairs. Synchronize moves, trims and deletion with explicit unlink.
- Regression: `frontend/tests/editor-state.test.mjs`, `frontend/tests/browser/editor.spec.js`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Existing manually authored independent audio remains independent.

### FE-036 — VERIFIED

Current source: `frontend/scripts/editor_server.py:292`. Implementation commit: `37913032df104f322caf5c5dad0e2ee085ccb325`.
- Reproduction: Manual mask validation rejects mismatched sources. Upload and registration are still separate, so rollback of a rejected NPY remains open.
- Root cause: Separate upload and registration calls retained a rejected NPY in the manual asset registry.
- Implementation: Existing mask route accepts a bounded combined request and rolls back bytes, published mask state and registry records on validation failure.
- Regression: `frontend/tests/test_editor_server.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: 12 Python and 2 Edge tests passed. Invalid upload leaves no media directory or registration. Valid source-bound mask is composed and rendered.
- Remaining: Connected server semantic registration is a separate owner dependency.

### FE-037 — PARTIAL

Current source: `frontend/src/editor.js:225`. Implementation commit: `13d391ad5ffdcbcc163d77a8bbfdea4639e097c1`.
- Reproduction: Targeted real mask/compose workflow passed before adding the direct proof assertion.
- Root cause: Preservation proof discarded after separation.
- Implementation: Save preservation data with the manual edit graph and source hashes.
- Regression: `frontend/tests/browser/editor.spec.js`
- Actual result: Two targeted Edge tests passed in 9.8 s, including direct source/background SHA and protected-layer assertions plus real decoded local export.
- Remaining: Native server semantic versions are unavailable.

### FE-038 — PARTIAL

Current source: `frontend/src/editor.js:216`. Implementation commit: `13d391ad5ffdcbcc163d77a8bbfdea4639e097c1`.
- Reproduction: Actual local mask separation workflow passed.
- Root cause: Project can change while async separation runs.
- Implementation: Require the same immutable graph after async validation and before commit.
- Regression: `frontend/tests/browser/editor.spec.js`
- Actual result: Two targeted Edge tests passed in 9.8 s. The real local separation and export branch passed.
- Remaining: Concurrent browser mutation fixture and server semantic editing remain unverified.

### FE-039 — PARTIAL

Current source: `frontend/src/editor-scene.js:63`. Implementation commit: `adac972e52e511a492fdf34f3d624ebd801c8e7e`.
- Reproduction: Pre-fix deterministic regressions reproduced mask clamping, retained rejected image promises, cache growth, leaked canvas save state and an old async frame painting over a new playhead.; The first canvas-error fixture lacked pause(); corrected the fixture and independently reproduced leaked save depth before changing production behavior.
- Root cause: Mask indexes were clamped, caches had no eviction, context restore was not in finally and asynchronous draws lacked generation guards.
- Implementation: Exact available source-time masks only; bounded count/estimated decoded-byte LRU caches with failed-promise eviction; load asynchronously before canvas save and restore in finally; abandon stale draws before painting.
- Regression: `frontend/tests/editor-scene.test.mjs`, `frontend/tests/browser/editor.spec.js`
- Actual result: 40 Node client/editor tests passed; exact adac972 browser suite 10 passed in 34.7s.
- Remaining: Concurrent media seek/audio synchronization still needs review; canonical Backend graph mapping awaits W6.

### FE-040 — VERIFIED

Current source: `frontend/src/pointer-gesture.js:2`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Drag lacks pointercancel handling.
- Implementation: Capture the pointer, roll back cancellation and release listeners on completion, cancellation or lost capture.
- Regression: `frontend/tests/browser/editor.spec.js`, `frontend/tests/pointer-gesture.test.mjs`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Cancellation dispatch is deterministic. Real drag and trim run in Edge.

### FE-041 — VERIFIED

Current source: `frontend/src/editor.js:26`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Canvas transform committed without validation.
- Implementation: Validate before every committed transform and discard invalid geometry.
- Regression: `frontend/tests/editor-state.test.mjs`, `frontend/tests/browser/editor.spec.js`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Legacy and connected editor commits share the validator.

### FE-042 — PARTIAL

Current source: `rendering/editor_adapter.py:16`. Implementation commit: `9b1e76c9fdd54e752acebcdaa4610d9d692fcc35`.
- Reproduction: At 4e5a548 rendering/editor_adapter.py was absent and A2 native export capability could not be qualified.; New native test initially detected frame-zero missing source pixels; corrected zero-based overlay intervals without padding.
- Root cause: Canonical editor graph had no server compositor implementation; legacy browser frames were the only editor export path.
- Implementation: Native immutable editor graph compiles through the existing renderer, returns full hash-bound QC and pending Core acceptance. Actual source frames/audio, graph/source preservation and cancellation verified.
- Regression: `rendering/tests/test_editor_adapter.py`
- Actual result: Native combined: 116 passed, 0 failed/skipped/deselected in 171.82s; actual Backend worker export and file-bound QC. Focused corrected 22 passed in 7.59s.
- Remaining: Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance.

### FE-043 — PARTIAL

Current source: `frontend/src/editor.js:274`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Node suite 78 passed, including the local Backend protocol test. Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Root cause: Export cannot cancel or resume connection.
- Implementation: Use Backend native jobs and persist job identity for reconnect. Verify artifact QC and reserve acceptance for Core.
- Regression: `frontend/tests/backend-session.test.mjs`, `rendering/tests/test_editor_adapter.py`
- Actual result: Combined Node suite 78 passed, including the local Backend protocol test. Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Remaining: Public native export and terminal cancellation still depend on integrated registration and verification.

### FE-044 — PARTIAL

Current source: `frontend/src/editor.js:291`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: canvas.toBlob may return null.
- Implementation: Fail before uploading an empty encoded frame.
- Regression: `frontend/tests/browser/editor.spec.js`
- Actual result: Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: Normal frames checked. A null encoder return was not directly injected.

### FE-045 — VERIFIED

Current source: `frontend/scripts/editor_server.py:20`. Implementation commit: `b05568c396c0b62d072bb0106bdb444dbc607192`.
- Reproduction: Six offline regressions failed before implementation: remote semantic module path, unbounded probe/estimated frame count, allocation before NPY header checks and three unauthorized GET cases.; Oversized NPY loading was mocked to raise before allocation in the reproduction; no heavy allocation attempted.; Actual tiny video/NPY fixtures verified W4 serialization binding and refusal of tampered source bytes.
- Root cause: Legacy adapter bypassed current checkout/contracts, used check_output without a probe deadline, estimated frame counts, loaded untrusted NPY before size checks and applied origin checks only to POST.
- Implementation: Import current assembled modules; bounded Core process/renderer probe with decoded frame count and video-stream duration; validate NPY header/dtype/size before memory mapping; persist via W4 serialize_layers(source=...); enforce identical local request policy for GET/POST.
- Regression: `frontend/tests/test_editor_server.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: 7 adapter tests passed in 2.13s. Exact 53d99b1: 11 real Edge browser tests passed in 33.1s. W6 integration 9424683: 136 offline tests passed in 8.75s.
- Remaining: Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs.

### FE-046 — VERIFIED

Current source: `frontend/src/product.js:94`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Edge suite 15 passed at the Studio source checkpoint. Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Root cause: generation/regeneration explicitly False; second execution contour.
- Implementation: Normal production page uses the same-origin Backend. Manual local editing remains an explicit separate compatibility path.
- Regression: `frontend/tests/browser/backend.spec.js`, `frontend/tests/test_backend_proxy.py`
- Actual result: Combined Edge suite 15 passed at the Studio source checkpoint. Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Remaining: The fixture advertises only configured capabilities.

### FE-047 — VERIFIED

Current source: `frontend/scripts/editor_server.py:58`. Implementation commit: `b05568c396c0b62d072bb0106bdb444dbc607192`.
- Reproduction: Six offline regressions failed before implementation: remote semantic module path, unbounded probe/estimated frame count, allocation before NPY header checks and three unauthorized GET cases.; Oversized NPY loading was mocked to raise before allocation in the reproduction; no heavy allocation attempted.; Actual tiny video/NPY fixtures verified W4 serialization binding and refusal of tampered source bytes.
- Root cause: Legacy adapter bypassed current checkout/contracts, used check_output without a probe deadline, estimated frame counts, loaded untrusted NPY before size checks and applied origin checks only to POST.
- Implementation: Import current assembled modules; bounded Core process/renderer probe with decoded frame count and video-stream duration; validate NPY header/dtype/size before memory mapping; persist via W4 serialize_layers(source=...); enforce identical local request policy for GET/POST.
- Regression: `frontend/tests/test_editor_server.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: 7 adapter tests passed in 2.13s. Exact 53d99b1: 11 real Edge browser tests passed in 33.1s. W6 integration 9424683: 136 offline tests passed in 8.75s.
- Remaining: Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs.

### FE-048 — VERIFIED

Current source: `frontend/scripts/editor_server.py:66`. Implementation commit: `b05568c396c0b62d072bb0106bdb444dbc607192`.
- Reproduction: Six offline regressions failed before implementation: remote semantic module path, unbounded probe/estimated frame count, allocation before NPY header checks and three unauthorized GET cases.; Oversized NPY loading was mocked to raise before allocation in the reproduction; no heavy allocation attempted.; Actual tiny video/NPY fixtures verified W4 serialization binding and refusal of tampered source bytes.
- Root cause: Legacy adapter bypassed current checkout/contracts, used check_output without a probe deadline, estimated frame counts, loaded untrusted NPY before size checks and applied origin checks only to POST.
- Implementation: Import current assembled modules; bounded Core process/renderer probe with decoded frame count and video-stream duration; validate NPY header/dtype/size before memory mapping; persist via W4 serialize_layers(source=...); enforce identical local request policy for GET/POST.
- Regression: `frontend/tests/test_editor_server.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: 7 adapter tests passed in 2.13s. Exact 53d99b1: 11 real Edge browser tests passed in 33.1s. W6 integration 9424683: 136 offline tests passed in 8.75s.
- Remaining: Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs.

### FE-049 — VERIFIED

Current source: `frontend/scripts/editor_server.py:94`. Implementation commit: `b05568c396c0b62d072bb0106bdb444dbc607192`.
- Reproduction: Six offline regressions failed before implementation: remote semantic module path, unbounded probe/estimated frame count, allocation before NPY header checks and three unauthorized GET cases.; Oversized NPY loading was mocked to raise before allocation in the reproduction; no heavy allocation attempted.; Actual tiny video/NPY fixtures verified W4 serialization binding and refusal of tampered source bytes.
- Root cause: Legacy adapter bypassed current checkout/contracts, used check_output without a probe deadline, estimated frame counts, loaded untrusted NPY before size checks and applied origin checks only to POST.
- Implementation: Import current assembled modules; bounded Core process/renderer probe with decoded frame count and video-stream duration; validate NPY header/dtype/size before memory mapping; persist via W4 serialize_layers(source=...); enforce identical local request policy for GET/POST.
- Regression: `frontend/tests/test_editor_server.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: 7 adapter tests passed in 2.13s. Exact 53d99b1: 11 real Edge browser tests passed in 33.1s. W6 integration 9424683: 136 offline tests passed in 8.75s.
- Remaining: Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs.

### FE-050 — PARTIAL

Current source: `frontend/scripts/editor_server.py:134`. Implementation commit: `b05568c396c0b62d072bb0106bdb444dbc607192`.
- Reproduction: Current local browser/adapter tests use actual source-bound mask fixtures, not live segmentation or identity judgements.
- Root cause: Historical snapshot code and tests did not establish current assembled production integration or model tracking confidence.
- Implementation: Current-checkout tests and W4 bindings now run; public tracking_verification explicitly remains NOT_VERIFIED for supplied mask geometry. Removed machine-specific Python import paths from browser tests.
- Regression: `frontend/tests/test_editor_server.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: 11 real local browser tests passed at 53d99b1; no live segmentation/provider quality result claimed.
- Remaining: Actual model confidence evidence and standard Backend production browser workflow remain incomplete.

### FE-051 — BLOCKED

Current source: `frontend/scripts/editor_server.py:167`. Implementation commit: `not implemented`.
- Reproduction: Existing conformance fixtures expose remaining Backend/client schema differences. Agent A owns the Python Backend validator.
- Root cause: Audit hypothesis; not yet independently verified at W0
- Implementation: none
- Regression: No current regression.
- Actual result: Checkpoint inspection confirmed the cited behavior or missing dependency. Original acceptance criterion has no passing regression in this checkpoint.
- Remaining: Existing conformance fixtures expose remaining Backend/client schema differences. Agent A owns the Python Backend validator.

### FE-052 — VERIFIED

Current source: `frontend/scripts/legacy_exports.py:78`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions. Combined Edge suite 15 passed at the Studio source checkpoint.
- Root cause: Frames can be overwritten during encoding.
- Implementation: Seal all inputs before rendering, reject late writes and replay the completed result without rendering twice.
- Regression: `frontend/tests/test_legacy_exports.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions. Combined Edge suite 15 passed at the Studio source checkpoint.
- Remaining: An interrupted render requires a new export.

### FE-053 — VERIFIED

Current source: `frontend/scripts/legacy_exports.py:41`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Root cause: Export sessions only RAM; temp files remain.
- Implementation: Persist sessions and terminal results, cap active work and frame storage, and expire sessions without deleting registered media.
- Regression: `frontend/tests/test_legacy_exports.py`
- Actual result: Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Remaining: Old unindexed render directories are preserved.

### FE-054 — VERIFIED

Current source: `frontend/scripts/legacy_exports.py:98`. Implementation commit: `06ca4f8c8ce82a963b91ad102d960db41d01ac57`.
- Reproduction: Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Root cause: Reads up to 256 MB in memory.
- Implementation: Stream exact declared upload bytes in bounded chunks and remove truncated files. Cap active HTTP connections.
- Regression: `frontend/tests/test_legacy_exports.py`, `frontend/tests/test_backend_proxy.py`
- Actual result: Combined Python suite 216 passed, including real native rendering and legacy lifecycle regressions.
- Remaining: The legacy frame route separately caps each encoded PNG at 16 MiB.

### FE-055 — PARTIAL

Current source: `rendering/editor_adapter.py:16`. Implementation commit: `9b1e76c9fdd54e752acebcdaa4610d9d692fcc35`.
- Reproduction: At 4e5a548 rendering/editor_adapter.py was absent and A2 native export capability could not be qualified.; New native test initially detected frame-zero missing source pixels; corrected zero-based overlay intervals without padding.
- Root cause: Canonical editor graph had no server compositor implementation; legacy browser frames were the only editor export path.
- Implementation: Native immutable editor graph compiles through the existing renderer, returns full hash-bound QC and pending Core acceptance. Actual source frames/audio, graph/source preservation and cancellation verified.
- Regression: `rendering/tests/test_editor_adapter.py`
- Actual result: Native combined: 116 passed, 0 failed/skipped/deselected in 171.82s; actual Backend worker export and file-bound QC. Focused corrected 22 passed in 7.59s.
- Remaining: Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance.

### FE-056 — PARTIAL

Current source: `rendering/editor_adapter.py:16`. Implementation commit: `9b1e76c9fdd54e752acebcdaa4610d9d692fcc35`.
- Reproduction: At 4e5a548 rendering/editor_adapter.py was absent and A2 native export capability could not be qualified.; New native test initially detected frame-zero missing source pixels; corrected zero-based overlay intervals without padding.
- Root cause: Canonical editor graph had no server compositor implementation; legacy browser frames were the only editor export path.
- Implementation: Native immutable editor graph compiles through the existing renderer, returns full hash-bound QC and pending Core acceptance. Actual source frames/audio, graph/source preservation and cancellation verified.
- Regression: `rendering/tests/test_editor_adapter.py`
- Actual result: Native combined: 116 passed, 0 failed/skipped/deselected in 171.82s; actual Backend worker export and file-bound QC. Focused corrected 22 passed in 7.59s.
- Remaining: Public native-export allowlist and approved font configuration are Agent A integration actions. Frontend wiring and semantic-mask/advanced typography parity remain incomplete; technical export remains pending Core acceptance.

### FE-057 — VERIFIED

Current source: `frontend/scripts/editor_server.py:229`. Implementation commit: `b05568c396c0b62d072bb0106bdb444dbc607192`.
- Reproduction: Six offline regressions failed before implementation: remote semantic module path, unbounded probe/estimated frame count, allocation before NPY header checks and three unauthorized GET cases.; Oversized NPY loading was mocked to raise before allocation in the reproduction; no heavy allocation attempted.; Actual tiny video/NPY fixtures verified W4 serialization binding and refusal of tampered source bytes.
- Root cause: Legacy adapter bypassed current checkout/contracts, used check_output without a probe deadline, estimated frame counts, loaded untrusted NPY before size checks and applied origin checks only to POST.
- Implementation: Import current assembled modules; bounded Core process/renderer probe with decoded frame count and video-stream duration; validate NPY header/dtype/size before memory mapping; persist via W4 serialize_layers(source=...); enforce identical local request policy for GET/POST.
- Regression: `frontend/tests/test_editor_server.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: 7 adapter tests passed in 2.13s. Exact 53d99b1: 11 real Edge browser tests passed in 33.1s. W6 integration 9424683: 136 offline tests passed in 8.75s.
- Remaining: Legacy editor is preserved, not the primary production API. VFR temporal mapping, native server export and full Backend/browser workflow remain tracked under their original IDs.

### FE-058 — PARTIAL

Current source: `frontend/tests/browser/editor.spec.js:1`. Implementation commit: `b05568c396c0b62d072bb0106bdb444dbc607192`.
- Reproduction: Current local browser/adapter tests use actual source-bound mask fixtures, not live segmentation or identity judgements.
- Root cause: Historical snapshot code and tests did not establish current assembled production integration or model tracking confidence.
- Implementation: Current-checkout tests and W4 bindings now run; public tracking_verification explicitly remains NOT_VERIFIED for supplied mask geometry. Removed machine-specific Python import paths from browser tests.
- Regression: `frontend/tests/test_editor_server.py`, `frontend/tests/browser/editor.spec.js`
- Actual result: 11 real local browser tests passed at 53d99b1; no live segmentation/provider quality result claimed.
- Remaining: Actual model confidence evidence and standard Backend production browser workflow remain incomplete.

## Additional findings (original 110 IDs unchanged)

### B-NEW-001 — VERIFIED

Current source: `creative/production.py:137`. Commit: `9bb293e8730af5c718a2de1e3d63c2e164fc5218`.
- Root cause: A sampled CheckResult.time_s was treated as a complete action interval and could authorize trimming away the actual action.
- Implementation: Only explicit observed.action_range_s can authorize a crop; require subject and camera ranges when both are mandatory. No crop preserves the entire original interval.
- Regression: `tests/test_creative_production.py::test_cr_complete_action_cannot_be_inferred_from_sampled_time_range`
- Actual result: Reproduced before fix; passed after fix in 237-test checkpoint.
- Remaining: Agent A must supply verified complete action ranges for real crops; sampled-frame judgements remain insufficient.

### B-NEW-002 — VERIFIED

Current source: `creative/routes.py:38`. Commit: `79bbcc8b18f4bca2b8af6be2c26584325e31584a`.
- Root cause: Stored H3 Max 768P five-second cost bound was $0.15. Public fal guidance inspected 2026-12-01 lists $0.08 per output second, contradicting the old $0.03/second assumption. Actual account billing was not executed or measured.
- Implementation: Remove the stale numeric admission bound from the route/spec. Retain unknown total exposure and $0 authorization; Core W2 refuses the unpriced production request.
- Regression: `tests/test_creative_pilot.py::test_stale_h3_price_cannot_authorize_production`
- Actual result: Passed within the 251-test checkpoint. Source: https://fal.ai/learn/tools/how-to-generate-ai-videos-with-an-api (updated 2026-10-18, inspected 2026-12-01).
- Remaining: Verified account-specific maximum charges including possible output overrun and evaluation remain unavailable.

### B-NEW-003 — VERIFIED

Current source: `rendering/render.py:155`. Commit: `f7ac20c62f64933b470c1c769b81be8e68096124`.
- Root cause: Mixed output had no explicit sample-count timestamp clock. Bounded raw reproduction produced an overflow-scale audio start timestamp and 24ms audio despite 72 video frames. Final normalized duration also reached 3.10s for a 3s timeline; technical QC rejected it. Exact internal FFmpeg cause remains unverified.
- Implementation: Anchor mixed audio to N/SR/TB; retain finite per-clip trims and remove redundant mux frame cap so both streams drain. Validate raw audio duration before normalization; resample/trim filtered output to exact timeline samples without padding truncated input.
- Regression: `rendering/tests/test_recovery.py::test_b_new_003_normalization_cannot_conceal_truncated_input_audio`
- Actual result: Three measured before/three after raw renders retained in RENDER_AUDIO_CLOCK.json; all three corrected outputs zero-based / 3s audio / 72 video frames. Final combined suite 206 passed in 150.64s.
- Remaining: Not a measured live reliability rate or proof of FFmpeg internals. No incorrect final acceptance was established; QC rejected the observed bad duration.

### B-NEW-004 — VERIFIED

Current source: `rendering/qc.py:81`. Commit: `718dfae10c743e99ff34fcb4aba832a7feee5668`.
- Root cause: Final technical QC allowed a decoded frame surplus/deficit of one even though the renderer compiles an exact integer frame count.
- Implementation: Require measured nb_frames to equal duration_ticks exactly. Keep video/audio duration and decode checks independent; no gate was lowered.
- Regression: `rendering/tests/test_recovery.py::test_final_frame_gate_requires_the_exact_compiled_frame_count`
- Actual result: Explicit mocked metadata: +/-1 frame cases failed before fix, exact-count control passed. After fix all 38 renderer recovery tests passed in 9.39s, including actual fractional-timing and audio renders.
- Remaining: The incorrect technical gate was reproduced; no actual incorrect final Core acceptance was established.

### B-NEW-005 — VERIFIED

Current source: `creative/production.py:245`. Commit: `1dd88839ac23c97b4d4c69a07955e7d515d39997`.
- Root cause: Concurrent source-photo shots with identical bytes published to the same destination; a Windows reader could lock another atomic replacement. Observed WinError 5 in B2 combined run (205 passed, 1 failed).
- Implementation: Keep content hashes but isolate copy publication paths by shot and stage.
- Regression: `tests/test_creative_production.py::test_b2_concurrent_reuse_of_identical_source_bytes_has_stage_owned_paths`
- Actual result: Combined 207 passed, 0 failed/skipped/deselected in 105.37s; final qualification metadata/scalar guard: 28 passed, 78 deselected in 34.72s.
- Remaining: No cross-process shared writable production directory guarantee; distinct runs should continue using their own workdir.

### B-NEW-006 — VERIFIED

Current source: `rendering/render.py:86`. Commit: `3cf63fe276d1c6a32c58f100afa6d334b0cdb8fb`.
- Root cause: Solid-color input entered the graph through FFmpeg default YUV conversion and was then marked BT.709. The decoded yellow departed from its authored RGB.
- Implementation: Generate solid cards in RGB and explicitly convert to BT.709 limited range before encoding.
- Regression: `rendering/tests/test_production_intent.py::test_actual_b3_edit_has_exact_frames_dissolve_graphic_and_exact_type`
- Actual result: Regression reproduced decoded [244,197,29] against target [240,206,38]. Corrected decode [240,205,38]. All 30 local renderer and creative tests passed.
- Remaining: Observed on the authored card fixture. No universal color-management or display calibration claim.

### B-NEW-007 — VERIFIED

Current source: `rendering/render.py:143`. Commit: `9b1e76c9fdd54e752acebcdaa4610d9d692fcc35`.
- Root cause: Overlay enable interval treated FFmpeg n as one-based; native frame-zero source was absent. Existing graphic activation used the same offset.
- Implementation: Use zero-based inclusive start and exclusive end minus one; exact boundary pixel regression.
- Regression: `rendering/tests/test_editor_adapter.py`
- Actual result: Native combined: 116 passed, 0 failed/skipped/deselected in 171.82s; actual Backend worker export and file-bound QC. Focused corrected 22 passed in 7.59s.
- Remaining: This confirms temporal activation for tested local sources, not general model quality.

### B-NEW-008 — VERIFIED

Current source: `rendering/production_intent.py:69`. Commit: `c6ce8cbbbfa300f6d5962e2f28f8d192e61d9e7e`.
- Root cause: Rotated MP4 protection was certified against the wrong display coordinates.
- Implementation: Carry measured noncanonical geometry to the region check and fail before encoding.
- Regression: `rendering/tests/test_production_intent.py`
- Actual result: Confirmed before/after on a real 90-degree display matrix fixture.
- Remaining: No automatic transform of protected boxes for rotated, reflected or anamorphic sources.

### B-NEW-009 — VERIFIED

Current source: `creative/production.py:164`. Commit: `c6ce8cbbbfa300f6d5962e2f28f8d192e61d9e7e`.
- Root cause: A nominal shot duration could accept an action that extends past the rounded delivery frame span.
- Implementation: Select and verify clips using the cumulatively allocated delivery frame count.
- Regression: `tests/test_creative_production.py`
- Actual result: A 0.21 s nominal shot accepted a 0.18 s localized action. Two frames at 12 fps correctly refuse it.
- Remaining: The checks still depend on source-bound action evidence.

