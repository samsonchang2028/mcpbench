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

## Results (2026-11-25, after T034 finished; scripted unpaid launches, owned resources only)

Admission at start: ~23 GiB available, load 0.75, no MCPBench containers running.
Config: the T021 scripted `smoke` images (agent 73bfe2ae…, evaluator ad01cbb5…, gateway
6ee4a033…, MCP c36b0cfc…), artifacts under `artifacts/t036-isolation-runs/`.

| Check | Result | Evidence |
|---|---|---|
| 0. Solo baseline | PASS: rc 0, `original_pass` true, comparison-valid, 10.9 s | `run-391fb0612c3977aaf0c77325` |
| 1. Second launch while the first holds `127.0.0.1:18081` | PASS: second launch rc 1, `quarantine.json` reason `launcher_incomplete`, no agent ran; first launch rc 0, `original_pass` true; 0 MCPBench containers left | A `run-37ef162fe0d98ff5d2b89b75`, B `run-bdefbb7f14e55493efb0dcc2` |
| 2. Same key, same ledger | PASS: second `HostedLedger.open` while the first holds the lock raises `LedgerError hosted_ledger_unavailable`; ledger sequence unchanged (1136). Live corroboration: T034 attempt 28's first try failed the same way with no grant or model call | ledger check transcript; PREREGISTRATION Deviation 4 addenda |
| 3. No cross-run contamination | PASS after seal (initially PARTIAL): each run had its own schema (`r_2b66…`, `r_a114…`, `r_f968…`); A and the solo run are `cleaned` with agent/verifier tokens cleared. Quarantined B is retained as `executing` (generation 0) with its agent-token hash still recorded; its `not_after` (04:38:27Z) has passed, so the token is expired, and the row was not sealed until the follow-up below | `bench_control.run_registry` |
| 4. Pressure abort | Not re-run (by design); covered by the live T045 #9 event and unit tests | — |

Finding for check 3: a quarantined launch leaves its registry row `executing` until expiry
instead of sealing it. It is inert after `not_after`, and quarantined evidence is kept on
purpose, but an explicit seal on quarantine would make the boundary immediate. Recorded as
a limitation; no concurrent benchmark numbers are reported (maximum concurrency stays 1).

Follow-up (2026-11-25 04:43Z/04:48Z): `scripts/t036-isolation/seal_expired.py --apply` moved
every expired, non-terminal registry row to `quarantined` with agent/verifier token hashes
cleared (83 rows, then run B after its grace period; prior state saved to
`artifacts/private/t036-seal-20261125-044315.json` and `-044858.json`). Registry now: 513
`cleaned`, 84 `quarantined`, 0 token hashes. Run schemas and evidence are kept. Check 3: PASS.
