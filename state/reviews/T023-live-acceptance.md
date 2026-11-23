# T023 one live OpenRouter draft — acceptance (2026-11-23)

Run `artifacts/private/t023-live-20261123-0228` (`run-4e294fa471dc61d3e1fc6bf8`), code `41630a1`.
Operator waived separate test/review agents; checks are the implementer's own.

| Criterion | Result | Evidence |
|---|---|---|
| Pinned model emits MCP tool calls | PASS | `openai/gpt-oss-20b` via `amazon-bedrock/eu-west-1` (no fallback); 2 model calls, 1 tool call (`billing_create_draft_invoice`). |
| Persisted invoice matches independent oracle | PASS | `db_oracle_pass=true`, `answer_pass=true`; invoice `INV-17B0A372D56C97425625C4557E9078C2`, totals computed server-side in integer cents. |
| Replay stable | PASS | verifier: `same-payload-replay`, `changed-payload-conflict`, `unchanged-state` all PASS; `replay_pass=true`. |
| Usage / cost / routing / host measurements saved | PASS | 2 generations, 832 prompt / 268 completion tokens, $0.00009844, `cost_basis` host-verified; `hosted-metrics.json`, `metrics-details.json`; `settlement_verified=true`. |
| Charges fit the $10 tranche | PASS | Shared ledger fully settled; key remaining $4.99948047. |
| Cleanup | PASS | `cleanup_pass=true`, `final_state_unchanged=true`, `comparison_valid=true`. |
