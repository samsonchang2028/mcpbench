# T024 ten executable tools — live PostgreSQL validation (2026-11-23)

Offline build already DONE (2cc0d84: ten MCP tools, ACLs, success/invalid/denied tests).
Live validation run: `artifacts/admission/t024-live-20261123-030752` (no model, no paid call), code `e7608ff`, images
`mcpbench-evaluator:t024`, `mcpbench-mcp:t024`, `mcpbench-gateway:paid-live` (ids in images.json).
Operator waived separate test/review agents; checks are the implementer's own.

Procedure (`scripts/t024-live/run_t024_reads.py`): fresh 60 s admission; one owned
ten-tool `billing-drafter` run on the baseline fixture prepared + activated by
`tests/integration/t024_harness.py` in the evaluator image on internal `mcpbench_db`;
real MCP + gateway via `DockerTransport.start_mcp`; opt-in
`TestLiveAllTenToolsExecuteSeededQueries` through 127.0.0.1:18081; stop; seal, settled
capture, reset to seed (fingerprint verified), mark cleaned.

| Criterion | Result |
|---|---|
| Catalog lists exactly the ten tools | PASS |
| All ten execute real seeded queries | PASS — 5 lists, get_customer/get_project/get_timesheet with real seeded IDs, server-computed draft (25 000 cents), get_invoice on that draft; MCP trace: 10 `tool.completed` |
| Invalid arguments rejected | PASS (`customer_id:"not valid"`) |
| Three-tool invoice unchanged | PASS — T023/T045 hosted drafts and the scripted smoke still pass |
| No credential in output | PASS |
| Cleanup | PASS — exactly the expected draft before reset; seed fingerprint after reset |

Notes: the scripted `reads10` scenario (04d6a34) cannot run through the native/scripted
path — its contract fixes context at 4 096 tokens and ten schemas exceed the byte bound;
it is retained as code but superseded by this direct live test. A first driver attempt
(03:07Z) failed on stale MCP/gateway containers left by quarantined scripted launches
(BUG-064, fixed); its prepared run is retained, never reused.
