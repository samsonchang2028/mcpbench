# T036 capacity review and bounded-concurrency plan (2026-11-24)

Written during the T034 campaign from code and recorded host evidence only; no test in
this document has run yet. Runtime checks run **after** T034 completes, because the
campaign is serial and must not share the host, port or ledger with any other run.

## Fresh capacity facts

| Resource | Observed / configured | Source |
|---|---|---|
| Host RAM | ~30 GiB total; ~22.7 GiB available at recent admissions | `artifacts/admission/*/admission.json` (`ram_min_gib`) |
| Admission floor | ≥ 20 GiB available for 60 s, no sustained swap, baseline containers unchanged | `launcher/resource_monitor.py` (`ADMIT_RAM`) |
| Per-run container limits | agent 512 MiB, MCP 256 MiB, gateway 64 MiB, evaluator 512 MiB (one at a time); CPU 1 / 0.5 / 0.1 / 0.5 | `launcher/transport.py` |
| Gateway endpoint | fixed `127.0.0.1:18081`, hard-coded in gateway host checks and the agent MCP client | `internal/gateway/gateway.go`, `internal/agent/mcp.go` |
| Spend ledger | one shared SQLite ledger, `flock(LOCK_EX|LOCK_NB)` held for the whole hosted run | `launcher/hosted_ledger.py` |
| Observed contention | T045 attempt 9 was interrupted by sustained host swap from a non-MCPBench workload (supervisor `trigger=swap_sustained`, signal delivered, attempt retained) | `artifacts/admission/t045-live-latest/monitor-20261123-0254.json` |

## Decision: maximum concurrency = 1 (by construction)

Two MCPBench runs cannot run at once: the second gateway cannot bind `127.0.0.1:18081`,
and the second hosted run cannot take the ledger lock. Memory alone would permit about
two runs above the admission floor, but the fixed endpoint and the single-writer
ledger are integrity properties (one loopback capability boundary, one spend authority),
so they are not relaxed for throughput. The campaign's serial design is therefore the
supported workload; no concurrent benchmark numbers will be reported.

## Planned isolation checks (after T034; owned resources only, no paid call)

1. **Second launch fails closed.** Start a scripted (unpaid) launch, then a second one
   while the first holds `:18081`. Expect: the second's MCP stack start fails
   (`service_health`/bind) and it is quarantined with its services abandoned
   (BUG-064); the first completes with an unchanged settled snapshot and passing grade.
2. **Same key, same ledger.** With the ledger held by a hosted run, a second hosted
   launch must fail at ledger open (`LedgerError`) before any evidence fetch, reservation
   or model call; key usage is unchanged.
3. **No cross-run contamination.** Per-run schemas `r_<sha256(run_id)[:32]>`, per-run
   capabilities and agent tokens: after checks 1–2, every touched run's registry row is
   sealed or cleaned, and the first run's settled snapshot equals its pre-check capture.
4. **Pressure abort.** Already exercised live by a real non-MCPBench pressure event
   (T045 #9). No synthetic memory pressure will be applied to the host, because that
   would interfere with homelab services; supervisor trigger, signal and retention
   logic is covered by `launcher/test_resource_monitor`-style unit tests.
