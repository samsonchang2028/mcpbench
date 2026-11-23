# T044 live probe — acceptance record (2026-11-23)

Accepted run: `artifacts/private/t044-probe-20261123-0223` (run `run-36d8709e0d6404c22f76eba8`),
code `f083d13`, images built at that head. Probe runner exit 0, launcher exit 0, no quarantine,
`verify_attempt.py` → `{"ok": true, "supervision": "child_exited"}`.

Reviewer/verifier roles: the operator waived separate test/review agents for this
lane; checks below are the implementer's own, against preserved evidence.

| # | Must prove | Result | Evidence |
|---|---|---|---|
| 1 | Provider identity, no fallback | PASS (amended pin) | `openai/gpt-oss-20b`, `provider.only=[amazon-bedrock/eu-west-1]`, `allow_fallbacks=false`. Pin moved from `deepinfra/bf16` after four HTTP 429s (operator approved). Every generation record: `provider_name=Amazon Bedrock`, final `endpoint_id=9dd64d3e-4b3f-4cf0-b045-35a2c5e1c821` (pinned in `openrouter-ledger/endpoint-pin.json`). **Limitation:** region is request-pinned, not proven; records report `data_region: global` (BUG-059). |
| 2 | ZDR / privacy | PASS | config `zdr=true`, `data_collection=deny`, `optional_logging=false`; endpoint on `/api/v1/endpoints/zdr` receipt. |
| 3 | Real usage | PASS | 4 generations, all `success`, tokens 407/51, 485/43, 594/43, 698/11; `trace_complete=true`, `comparison_valid=true`. |
| 4 | Settlement | PASS | `hosted-settled.json` `settlement_verified=true`. Shared ledger: 4 grants, all `settled`, 0 outstanding, total 421 090 nanoUSD = key usage delta ($0.00042109) to the nanodollar. Two of those grants (20:35Z, 02:16Z) were stranded and settled by `reconcile_attempt.py` through the live host verifier. |
| 5 | Agent boundary | PASS | Same UID 1000, read-only rootfs, cap-drop ALL, fixed mounts; CA bundle present (BUG-057 resolved — 4 TLS calls succeeded). |
| 6 | Task scope | PASS | `baseline-project`, read-only, `billing-reader`; executed tools `billing_list_customers`, `billing_list_projects`; db-oracle assertion PASS (no writes). |
| 7 | Monitor | PASS | `supervision_ended=child_exited`, `trigger=null`, `interrupted=false`. |

Task outcome (not an acceptance criterion): answer assertion FAIL — the model returned
`PRJ-7F3A`, not the expected active project. This is a legitimate benchmark result.

Bugs found and fixed on the way: BUG-058 (smoke3 exposure vs nine-tool task), BUG-059
(no endpoint slug in generation records; empty-MCP settlement; per-run ledgers),
BUG-060 (quota walk race killing finalize). Total OpenRouter spend for all T044
attempts: $0.00042109.
