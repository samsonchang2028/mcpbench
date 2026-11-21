# T022 hosted live-call readiness — preflight (2026-11-21)

Task **T022** stays WAITING until **T044 live probe** succeeds. This records
offline readiness evidence only (no OpenRouter spend).

Evidence: `artifacts/admission/t044-probe-latest/preflight.json` from
`scripts/t044-probe/preflight.py`.

| Check | Result |
|---|---|
| Git clean (app commits) | PASS |
| `mcpbench-db-1` healthy | PASS |
| `mcpbench_db` internal network | PASS |
| `openrouter.ai` DNS | PASS |
| TLS peer certificate (sha256) | PASS |
| API key file mode 0400 | PASS |
| T018/T019 private path roots present | PASS |
| Account credits > usage | **FAIL** (account_remaining $0; key limit_remaining $5; effective $0) |

**Already satisfied for hosted pin (no spend):** T044 code on main, APPROVE review,
`deepinfra/bf16` + strict ZDR metadata collection, BUG054 supervisor merged,
agent CA bundle built (`sha256:42a53b6d…`), T020/T021/T046 prerequisites DONE.

**Draft review:** `state/reviews/T022-readiness-review.md`.

**UNRUN for T022 close:** T044 live probe, post-probe ledger/settlement artifacts,
fresh admission immediately before first paid call, remaining-tranche arithmetic
after probe charge, independent O/R/V review of the full bundle.