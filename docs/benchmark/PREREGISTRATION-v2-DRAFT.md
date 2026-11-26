# MCPBench campaign v2 preregistration — DRAFT (not published)

Status: **DRAFT for user approval, 2026-11-26.** Not a publication: hashes marked TBD are filled
after T049 (catalog v2) and T050 (held-out v2 tasks) are integrated, and the file is published by
committing it under its final name before any v2 held-out attempt. Campaign v1
(`PREREGISTRATION.md`, T034) stays closed and unchanged.

## 0. Why a second campaign

Campaign v1 could not answer its question: with `openai/gpt-oss-20b` and an 8 192-token window,
full context could not run at 100/1000 tools, and the v1 scaled catalogs (about 200 near-copies
per billing domain) made the needed tools unexposable for every ranked strategy (offline replay of
the production selectors, 0/27 cells at each of 100 and 1000). Campaign v2 changes the model and
window (profile P2) and the catalog family (v2, breadth-style). Its results are reported
separately and never pooled with v1.

**Held-out reuse rule.** The three v1 held-out prompts were used on 2026-11-25 in the offline
exposure analysis that motivated catalog v2. They are therefore not held out for v2 and are
reclassified as development tasks for v2. Campaign v2 uses three new held-out task families
(T050), generated and hash-assigned before any v2 index is built, and never used for any choice.

## 1. Question

Unchanged from v1: how do full context, semantic top-k, hybrid BM25 + vector and hierarchical
domain routing compare on task success, tokens, latency and cost as the catalog grows from 10
to 100 to 1000 tools, with equal permissions, fixtures, model, settings and budgets? Here the
catalog grows in breadth (unrelated domains), with a fixed 10 % share of billing near-duplicates.

## 2. Frozen identities (TBD values filled before publication)

| Item | Value |
|---|---|
| Model / route | `google/gemma-4-31b-it` via OpenRouter, `provider.only=[deepinfra/fp8]`, no fallbacks, `require_parameters=true`, ZDR, `data_collection=deny`, `transforms: []` (profile P2) |
| Settlement identity | generation model `google/gemma-4-31b-it` or exactly `google/gemma-4-31b-it-20260402` (BUG-080 allowlist) |
| Hosted settings | P2: context 262 144, completion 4 096, reasoning low, temperature 0, 8 model requests, 12 tool calls, 1 transient retry, 300 s per call, 300 s per task; frozen-settings hash TBD |
| Protocol | `contracts/retrieval/v2/protocol.json` sha256 TBD (20 domains, `max_domains` 3) |
| Embedder | unchanged production MiniLM pin, config sha256 `bfefeccb7abaadf81c859321491b344c269e3739f62abfe400481a2fc5afaba5` |
| Catalogs | `catalog/scaled-v2/` 10/100/1000, generator version 2, seed 20261125; sha256 TBD |
| Real-tool descriptions (v2 only) | Ten frozen descriptions (T049 pass 1, overlay sha256 TBD), written by the orchestrator before any v2 measurement after the offline exposure check showed one-line descriptions made the needed tools unexposable even at 10 tools. Served identically to every strategy; v1 descriptions unchanged |
| Fixture | unchanged `eval/fixtures/v1/fixture.json` sha256 `d44eb33a…` |
| Held-out corpus | `eval/fixtures/heldout-v2/manifest.json` sha256 `8cbc75ce692c4c79497450453c5f38f4a7d138ae6fd0705b058344d819f29c43` (T050); task files `tasks/advisory-timesheet-project-id.json` `293a5df1de174e7919f6399583d7c9a5b8f75295afaeaef9bf6d6ad7ea20c822`, `tasks/draft-studio-advisory-invoice-alt-f.json` `9d231c3d183294c0d96da82d101632a73adec19ec12e30e6daca33b486fbd6da`, `tasks/studio-billable-timesheet-ids.json` `56be42601d7a7982f474efff6484e734f5e28494b64f5db9c7d9e54f9c3ff83a` |
| Campaign manifest | `docs/benchmark/campaign/t051-v2.json` sha256 TBD |

## 3. Tasks

Three new held-out families (T050), on the unchanged fixture, each multi-step by construction:

- `draft-studio-advisory-invoice-alt-f` (drafter): draft invoice for Juniper Lantern Studio, three
  hours of advisory consulting, 2026-11-16 / 2026-11-30 (customer and item named in prose).
- `advisory-timesheet-project-id` (reader): the project that has a billable advisory-consulting
  timesheet dated 2026-11-06 (item name → item → timesheet → project).
- `studio-billable-timesheet-ids` (reader): billable timesheets dated 2026-11-06 on any project
  of Juniper Lantern Studio (customer name → customer → timesheets).

Families were written before their split was computed; one that hashed to development took the
first suffix of `-alt`, `-alt-b`, … that hashes to held_out under the unchanged split rule (only
the invoice family needed one). Expected answers are re-derived from the seed by independent
predicates (`eval/fixtures/heldout.py`). The read answers coincide with records used by
development or v1 tasks (the fixture has two of each record), but the prompts and lookup paths
are new. Limitation: three tasks on one synthetic fixture.

## 4. Design and counts

- 90 cells per repetition (full context + 3 ranked strategies × k ∈ {3, 5, 10}, × 3 sizes ×
  3 tasks), **r = 3 (user decision, 2026-11-26): 270 attempts**, serial, run IDs
  `run-t051-001…270`.
- Order: 3 blocks, each containing every cell once, shuffled with `random.Random(20261126 + block)`.
- Time estimate from the T048 probe (P2, development tasks): per-attempt wall p90 ≈ 180 s plus
  settlement and admission overhead → about 10–11 h. Spend estimate ≈ $0.40 per block (full
  context at 1000 tools ≈ $0.03–0.09 per attempt; ranked ≈ $0.001–0.004), ≈ $1.20 total. Key:
  the existing key (limit $5, $4.71 remaining on 2026-11-26, expires 2026-11-28T17:03Z); if the
  campaign cannot finish before expiry it stops under the stop rule and resumes on a new key.

## 5. Execution rules and exclusions

As v1 §5, plus:
- **Outage guard** (`scripts/t044-probe/outage_guard.py`): after a launched attempt that never
  received a successful model call with a transport/provider failure, launches pause ≥ 10 min
  until the pinned endpoint is listed healthy 3 checks in a row. The affected attempt stays a row
  (failure, comparison-invalid as infrastructure). If the guard gives up (6 h), the campaign
  stops under the stop rule.
- Attempts refused before launch (no run directory) run once more at the end of the campaign
  under the not-started rule (BUG-078), in manifest order; one refused again is logged
  `not_started_final` and reported as not started. After a runner restart, a not-started row is
  retried in its manifest position (its execution position is noted, as v1 Deviation 3).
- Grants reconcile through the host verifiers before the next attempt (as v1).
- The runner runs detached (survives SSH loss); the orchestrator session runs under tmux.

## 6. Analysis plan

Identical to v1 §6 (Wilson intervals, paired bootstrap vs full context, seed 20261126, 10 000
resamples, sensitivity with invalid rows as failures, descriptive interpretation), plus:
- **Exposure table** (offline, model-free): for each ranked cell, whether every needed real tool
  was exposed, computed from the recorded selection traces; reported next to success so
  retrieval failures and model failures are separated.
- Full-context overflow and the 300 s task timeout are reported per cell (timeouts at 1000 tools
  are a known risk from the T048 probe).
- v1 results are cited only as a separate near-duplicate stress condition.

## 7. Open items before publication

1. T049 integrated (review APPROVE, tests PASS), v2 hashes filled.
2. T050 held-out v2 tasks generated and registered by file hash.
3. Key receipt re-verified at launch (existing key; remaining limit ≥ $2.50 and ≥ 12 h to expiry).
4. Campaign runner `scripts/t051-campaign/` with the outage guard wired in; frozen manifest.
4a. Addendum A (after publication, before any held-out attempt): for each N in 10/100/1000, with
   TASKS="eval/fixtures/v1/tasks/*.json,contracts/v1/*task*.example.json,eval/fixtures/heldout-v2/tasks/*.json"
   and GATE="--protocol mcpbench-retrieval-v2 --tasks $TASKS --held-out-after docs/benchmark/PREREGISTRATION-v2.md":
   `catalog-build embed-inputs --catalog catalog/scaled-v2/N.snapshot.json $GATE --out IN`;
   `python -m tools.embedder.build --inputs IN --out catalog/scaled-v2/N.prod-vectors.json` (pinned CPU
   embedder, sockets refused); `catalog-build build ... --embedder prod --vectors ... $GATE`; then
   `catalog-build verify` with the same flags. Tool and development query vectors must stay
   byte-identical and exactly three held-out query vectors are added per index. `run_t051.py verify` refuses an index without them.
5. User approval of this file.
