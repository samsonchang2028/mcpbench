# T020 runtime security proof (2026-11-21)

Verdict: **APPROVE** by independent evidence reviewer (task 91544a8e), no P0/P1.

Evidence: `artifacts/admission/t020-runtime-20261121/` — images built from
d299cab (evaluator 9d4316…, mcp 1df032…, gateway 67fb14…, agent 499d0d…),
three passing admissions, `attempt-02/` (steps.jsonl, go-test outputs,
service-proof.json, agent-proof.json, owned-cids.txt, post-run-check.json).

## Result (attempt 02)

- Drafter suite: 54 PASS / 0 FAIL / 0 SKIP — 41 authentication cases (8
  credential cases × 4 MCP methods plus parents) and 13 unauthorized-tool and
  routing-argument cases with exact codes (401 bounded bodies,
  `invalid_arguments` non-retryable for injected identity/URL/command/key
  fields, JSON-RPC -32602 for unknown/reset/admin/shell/fetch tools).
- Reader suite: 1 PASS — `authorization_denied`, non-retryable, two-tool catalog.
- Zero writes: read-only grader snapshots of all seven tables unchanged for the
  drafter, peer (TENANT-002), reader, expired and sealed mappings; cleanup
  re-proved before = after = settled after five seal receipts, then reset to
  seed fingerprints.
- Services: live unauthenticated 401; gateway env PATH/HOME/TMPDIR only, no mounts.
- Agent boundary: launcher's exact agent flags and mounts with `/app/agent`
  replaced by a fixed sandbox probe; `/proc/1/environ` and mount sources match.
- No secret material in public evidence (64-hex only image/container IDs).

Attempt 01 failed (trace config carried five secrets; MCP accepts at most two)
and is retained; its cohort was cleaned.

## Accepted deviations (P3)

- One before/after pair spans drafter and reader phases (denied calls can only
  add rows, so net zero implies zero per phase; attribution per phase lost).
- Sandbox probe hard-codes the five environment values rather than reading them
  from the launcher command.
- Expired/sealed/peer mappings come from the reviewed T046 harness.

## Residuals (P2) and UNRUN

- Attempt 02 has no monitor record (supervisor crashed on a docker inspect race;
  fixed in BUG054). post-run-check.json shows baseline equal and no regression.
- Sanitized public export for attempt 02:
  `artifacts/admission/t020-runtime-20261121/attempt-02/public-security-export.json`
  (generator `tests/security/export_public_evidence.py`; Go case matrix, mapping
  receipts without capabilities, reader `authorization_denied` event projection).
- UNRUN: denied calls through a real model-driven agent; a launcher-receipted
  `/app/agent` process boundary; host-network egress confinement (documented
  residual); hosted boundary (T044).
