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
| Catalogs | `catalog/scaled-v2/` 10/100/1000 (10 = real ten-tool snapshot), generator version 2, seed 20261125; sha256 TBD |
| Fixture | unchanged `eval/fixtures/v1/fixture.json` sha256 `d44eb33a…` |
| Held-out corpus | `eval/fixtures/heldout-v2/manifest.json` sha256 TBD (T050) |
| Campaign manifest | `docs/benchmark/campaign/t051-v2.json` sha256 TBD |

## 3. Tasks

Three new held-out families (T050) with the same structure as v1: one draft invoice that names the
customer and item in prose (drafter), one project-ID lookup and one timesheet-ID lookup (reader).
They are multi-step by construction (name → ID → record). Expected answers re-derived from the
seed by independent predicates. Limitation: three tasks on one synthetic fixture.

## 4. Design and counts

- 90 cells per repetition (full context + 3 ranked strategies × k ∈ {3, 5, 10}, × 3 sizes ×
  3 tasks), **r = 3 (user decision, 2026-11-26): 270 attempts**, serial, run IDs
  `run-t051-001…270`.
- Order: 3 blocks, each containing every cell once, shuffled with `random.Random(20261126 + block)`.
- Time estimate from the T048 probe (P2, development tasks): per-attempt wall p90 ≈ 180 s plus
  settlement and admission overhead → about 10–11 h. Spend estimate ≈ $0.40 per block (full
  context at 1000 tools ≈ $0.03–0.09 per attempt; ranked ≈ $0.001–0.004), ≈ $1.20 total; key
  limit $10 (new key, user-created).

## 5. Execution rules and exclusions

As v1 §5, plus:
- **Outage guard** (`scripts/t044-probe/outage_guard.py`): after a launched attempt that never
  received a successful model call with a transport/provider failure, launches pause ≥ 10 min
  until the pinned endpoint is listed healthy 3 checks in a row. The affected attempt stays a row
  (failure, comparison-invalid as infrastructure). If the guard gives up (6 h), the campaign
  stops under the stop rule.
- Attempts refused before launch (no run directory) run at the end of the campaign under the
  not-started rule (BUG-078), in manifest order.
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
3. New OpenRouter key with a $10 limit (user); key receipt re-verified.
4. Campaign runner `scripts/t051-campaign/` with the outage guard wired in; frozen manifest.
5. User approval of this file.
