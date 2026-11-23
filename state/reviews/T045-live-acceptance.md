# T045 repeated full-context invoice baseline — acceptance (2026-11-23)

Frozen plan `eval/export/plans/t045-dev-baseline-invoice-v1.json`, plan hash
`30df0bef5f982b45ff7c828f5329c7374ac8c08eefd3617138f9540987147eb1`, committed (`ee72ac2`)
before the first paid call of the cohort. Development cohort only (`held_out=false`);
10 serial attempts, `baseline-invoice`, full-context over the ten-tool catalog,
`openai/gpt-oss-20b` via `amazon-bedrock/eu-west-1`, frozen settings hash `b823f5a5…`,
spend upper bound $3.5651392. Operator waived separate test/review agents.

Export: `artifacts/exports/t045-dev-baseline-invoice-v1-r2/attempts.v1.{csv,json}` (schema v1,
one row per planned attempt; the first export `…-v1/` is kept and predates BUG-062).

| # | Outcome | Notes |
|---|---|---|
| 001–003, 005, 010 | success, comparison-valid | 2 model / 1 tool call each, ~1 500 tokens, ~$0.000125 |
| 004 | success; replay verdict false | **Grader false negative (BUG-061)**: trimmed `created_at` fraction; agent, server and verifier correct. Retained, not regraded. |
| 006, 008 | quarantined (agent protocol_error) | In-loop identity lag (BUG-063); charges settled later by `reconcile_attempt.py` through the host verifier. |
| 007 | invoice created, no answer | Identity lag on the second call (BUG-063); routing reported unknown, not mismatched (BUG-062). |
| 009 | success; monitor interrupt at finalize | Host swap sustained (non-MCPBench workload); retained as `incomplete`. |

Totals: task successes 7/10 (8 attempted to grading); comparison-valid 5. Spend
$0.00109712 — artifact usage = shared-ledger settled amounts per attempt, 0 outstanding;
export `known_cost` ($0.00100682) excludes only the two quarantined attempts' $0.0000903.
All spend within the frozen bound and the $10 tranche.

Reconciliation check (this record): row order == plan order; per-attempt agent usage cost ==
ledger `settled_nano_usd`; no mismatches.

Open: BUG-063 (identity lag) must be decided before the T033/T034 campaign.
