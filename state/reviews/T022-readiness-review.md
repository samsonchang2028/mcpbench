# T022 hosted live-call readiness — review draft (2026-11-21)

**Verdict:** **WAITING** — cannot close without T044 live probe and post-probe ledger proof.

## Offline gates (no spend)

| Requirement | Evidence | Status |
|---|---|---|
| Git clean at run time | `preflight.py` | PASS (when clean) |
| DB compose healthy | `preflight.py` | PASS |
| Internal `mcpbench_db` network | `preflight.py` | PASS |
| OpenRouter DNS/TLS | `preflight.py` | PASS |
| API key mode 0400 | `preflight.py` | PASS |
| T018/T019 private roots | `preflight.py` | PASS |
| Instant RAM ≥ 20 GiB | `preflight.py` `ram_instant` | PASS (spot; 60s still required at run) |
| `paid-live` tags match `images.json` | `preflight.py` `images_head_sync` | PASS (docs-only drift ok @ a707ea2) |
| Account effective spend > 0 | `budget.py` / preflight | **FAIL** ($0 account) |
| T044 code review | `T044-code-review.md` | APPROVE |
| BUG054 supervisor | main + probe supervision | DONE |
| Probe images at HEAD | `T044-build-20261121.md` | PASS at last build |
| Model pin + ZDR policy | code + migration docs | OFFLINE satisfied |

## UNRUN for T022 DONE

- T044 live harmless probe with real generation/settlement artifacts
- Fresh admission immediately before first paid call (not this document’s date)
- Remaining-tranche arithmetic after probe charge (ledger-reconciled)
- Independent O/R/V on full bundle including monitor.json

## Operator sequence after credits

See `state/CURRENT.md` and `T044-probe-runbook.md`.