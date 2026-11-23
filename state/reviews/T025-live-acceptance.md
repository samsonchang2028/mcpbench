# T025 ten-tool full-context baseline — development smoke (2026-11-23)

Runner `scripts/t025-live/run_t025_smoke.py` (`afa749a`); attempts under
`artifacts/private/t025-runs/attempts/`. Three serial attempts, split=development only (no
held-out task opened), `openai/gpt-oss-20b` via `amazon-bedrock/eu-west-1`, pinned full-context
over the ten-tool catalog, frozen T045 budgets/config. Operator waived separate R/V.

| Task | Agent | Answer | DB oracle | Comparison-valid | Calls (model/tool) | Failures | Cost |
|---|---|---|---|---|---|---|---|
| baseline-invoice | completed | PASS | PASS | yes | 2 / 1 | — | $0.00012698 |
| baseline-project | completed | FAIL | PASS | yes | 4 / 3 | invalid_arguments, answer_invalid | $0.00017508 |
| baseline-time | failed | FAIL | PASS | yes | 4 / 4 | invalid_arguments, context_overflow, no_result, answer_invalid | $0.00019617 |

Every attempt has complete grades, agent + MCP traces, reset check and cleanup
(`cleanup_pass`, `final_state_unchanged`, `artifact_complete` all true); all three grants settled
with host provider proof. Observations for T033 (not tuning): the read tasks show invalid tool
arguments, and the timesheet task exhausts the 8 192-token window after four tool results.
