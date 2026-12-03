# Artistic review integration handoff

Base: ff0e524302d6697787c4c767c5e97cf3398574b1. Isolated helper and test patch; not a live rollout.

- core.artistic.review_final_cut(report, plan, vlm, workdir=..., deadline=...) returns a copy of the final-cut report with advisory sampled-frame predictions bound to subject and plan hashes.
- final_cut_review_items() adds six cold uploads and one VLM request per reviewed candidate. No additional inference by default. Sparse stills cannot score soundtrack cohesion or editing rhythm. Mandatory checks are unchanged.
- Agent A: explicitly include these items in existing final-cut admission and Creative quote only for deliberately enabled artistic review. Use the existing GatewayVLM with the admitted VLM price. Run after mandatory checks under the admitted stage and bounded deadline; on failure retain the original report and log the reason. Compare only eligible candidates using existing compare_candidates. Never override technical gates. Default off until integrated tests pass.
- Verify actual Gateway consumption of the allowance, including refusal before upload for insufficient family allowance. The helper tests use stand-ins, not actual transport admission.
- Recompute evaluator fingerprint after integration and rebind verified prices.
- Tests added, not executed in connector session: python -m pytest tests/test_artistic_final_cut_review.py tests/test_artistic_and_analyzers.py tests/test_final_cut_admission.py -q
- No paid inference, uploads, main merge or force push.

Follow-up: artistic preflight also checks the exact admitted VLM price, the required zero-price upload entry, and remaining family allowance before and after sampling. Added real Gateway/SyncGateway integration tests with a local Recording transport, including allowance exhaustion and short-allowance refusal. These tests are authored, not executed in this session. Agent A should integrate both helper commits (or merge the helper branch) and run the targeted command above. The current Core Gateway accepts explicit caller estimates for other final-cut consumers; this patch guards only the artistic helper and does not change shared Gateway behavior.
