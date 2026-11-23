# T022 hosted live-call readiness — 2026-11-23

Head `72a34f5` (+ BUGS status update). Paid calls approved by the operator.
Reviewer/verifier roles: operator waived separate test/review agents; checks are
the implementer's own against recorded evidence.

| Criterion | Result | Evidence |
|---|---|---|
| Fresh host admission | PASS | `scripts/t044-probe/preflight.py` 10/10: RAM 22.7 GiB instant, DB compose healthy, `mcpbench_db` internal, key file 0400, paths present; launcher 60 s admission passes before every paid run. |
| DNS / TLS | PASS | `openrouter.ai` resolves; TLS peer `1aa87c27…` matches the T044 evidence receipts. |
| Pinned model / provider / retention / price / config | PASS (amended) | `openai/gpt-oss-20b`, `provider.only=[amazon-bedrock/eu-west-1]`, `allow_fallbacks=false`, `require_parameters=true`, `max_price` = listed $0.07 / $0.15 per M. Generation provenance: provider name + pinned `endpoint_id 9dd64d3e…` (BUG-059; region request-pinned, not proven). |
| Strict ZDR | PASS | `zdr=true`, `data_collection=deny`, `optional_logging=false`; endpoint on ZDR list (T044 receipts). |
| Remaining aggregate spend | PASS | Key limit $5, key remaining $4.99957891; account remaining $9.80; project cap $10. Shared ledger settled total 421 090 nanoUSD = key usage, 0 outstanding. |
| Deterministic checks | PASS | `make check` (lock, Go test/vet/build, 190 Python), hosted/launcher suites (92 + 74), probe-script tests. |
| No open P0/P1 | PASS | BUG-055/056 resolved per state/reviews/T046-runtime.md; BUG-057 verified live; BUG-058–060 fixed. |
| Monitoring / abort | PASS | Supervisor (BUG-054) used on every run; T044 accepted run `child_exited`, no trigger. |
| Live hosted proof | PASS | T044 accepted: state/reviews/T044-live-acceptance.md. |

Readiness: **GO** for T023 (one live draft invoice).
