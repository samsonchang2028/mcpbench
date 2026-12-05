# MCPBench campaign v2 preregistration

Status: **published 2026-11-26** by committing this file before any v2 held-out attempt and
before any v2 index holds held-out query vectors. The user chose the design (Gemma P2, catalog v2,
r = 3, serial, all cells) and the v2 real-tool descriptions. Addendum A (campaign index hashes)
and the campaign manifest hash are appended after publication and before the first held-out
attempt. Campaign v1 (`PREREGISTRATION.md`, T034) stays closed and unchanged.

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

## 2. Frozen identities

| Item | Value |
|---|---|
| Model / route | `google/gemma-4-31b-it` via OpenRouter, `provider.only=[deepinfra/fp8]`, no fallbacks, `require_parameters=true`, ZDR, `data_collection=deny`, `transforms: []` (profile P2) |
| Settlement identity | generation model `google/gemma-4-31b-it` or exactly `google/gemma-4-31b-it-20260402` (BUG-080 allowlist) |
| Hosted settings | P2: context 262 144, completion 4 096, reasoning low, temperature 0, 8 model requests, 12 tool calls, 1 transient retry, 300 s per call, 300 s per task; frozen-settings hash (`eval/export/plan.py` `frozen_config_hash`) `6cda5692b7a5a921cf1878f9628ecf6a4f96d1c09a2576ee395d0e245862372a`; token rates $0.20/M prompt, $0.40/M completion |
| Protocol | `contracts/retrieval/v2/protocol.json` sha256 `89ea0461080b02a526bcf359a05683b6881b454916915d188faeb01450bca574` (20 domains, `max_domains` 3) |
| Embedder | unchanged production MiniLM pin, config sha256 `bfefeccb7abaadf81c859321491b344c269e3739f62abfe400481a2fc5afaba5` |
| Catalogs | `catalog/scaled-v2/` 10/100/1000, generator version 2, seed 20261125; catalog sha256 10 `5523abbd497b910922bc2124ce3ae26593b55a53f1ac0729e3ab5d98559352b4` (`billing-breadth-10`), 100 `9c7d05cd9705c5d4f9d863935c0ac12a3d4f07d9f1b39d4c693cfeeb3833dc94`, 1000 `a612741118a09ad39faf0ef34c60100c9cd2298b46f627a2e89f0840c6d7de01`; served via `billing-mcp --catalog-family 2` and agent `--protocol mcpbench-retrieval-v2` |
| Real-tool descriptions (v2 only) | Ten frozen descriptions (T049 pass 1, overlay sha256 `aa198a92f04a6a2bc54819ecdea9f7a6cd3e74525c86d42a2dcdf3e921e5dba3`), written by the orchestrator before any v2 measurement after the offline exposure check showed one-line descriptions made the needed tools unexposable even at 10 tools. Served identically to every strategy; v1 descriptions unchanged |
| Fixture | unchanged `eval/fixtures/v1/fixture.json` sha256 `d44eb33a…` |
| Held-out corpus | `eval/fixtures/heldout-v2/manifest.json` sha256 `8cbc75ce692c4c79497450453c5f38f4a7d138ae6fd0705b058344d819f29c43` (T050); task files `tasks/advisory-timesheet-project-id.json` `293a5df1de174e7919f6399583d7c9a5b8f75295afaeaef9bf6d6ad7ea20c822`, `tasks/draft-studio-advisory-invoice-alt-f.json` `9d231c3d183294c0d96da82d101632a73adec19ec12e30e6daca33b486fbd6da`, `tasks/studio-billable-timesheet-ids.json` `56be42601d7a7982f474efff6484e734f5e28494b64f5db9c7d9e54f9c3ff83a` |
| Campaign manifest | `docs/benchmark/campaign/t051-v2.json`, derived by `scripts/t051-campaign/run_t051.py freeze` from the seed below; its canonical hash is recorded in Addendum A |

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

## 5a. Predictions made before the campaign (offline, model-free)

The offline exposure tool (`scripts/t049-exposure`, production selectors and indexes) was run on
the v2 development tasks (the v1 held-out families) only. Cells in which every needed real tool
is exposed: catalog v2 size 10: 15/27; size 100: 4/27 (hybrid 1/9, hierarchical 3/9); size
1000: 0/27 (`billing_list_customers` never exposed). We therefore expect ranked strategies at
1000 tools to fail mostly for retrieval reasons, and full context (about 113 K tokens at 1000
tools, inside the 262 K window) to be the only strategy able to succeed there, subject to the
300 s task timeout. These predictions do not change the design or the analysis; they are
reported beside the results.

**Disclosure.** While integrating T050 the T049 implementer saw the three held-out v2 prompts
once in a `git diff`; nothing was computed on them and no parameter was chosen with them. The
orchestrator wrote them. No v2 held-out task has been run or embedded.

## 6. Analysis plan

Identical to v1 §6 (Wilson intervals, paired bootstrap vs full context, seed 20261126, 10 000
resamples, sensitivity with invalid rows as failures, descriptive interpretation), plus:
- **Exposure table** (offline, model-free): for each ranked cell, whether every needed real tool
  was exposed, computed from the recorded selection traces; reported next to success so
  retrieval failures and model failures are separated.
- Full-context overflow and the 300 s task timeout are reported per cell (timeouts at 1000 tools
  are a known risk from the T048 probe).
- v1 results are cited only as a separate near-duplicate stress condition.

## 7. Steps after publication (before the first held-out attempt)

1. Done: T049 and T050 integrated (`ad8cbf6`, review APPROVE, `make check` PASS); hashes above.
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
5. Analysis: `eval.export.campaign` then `python -m analysis run --protocol contracts/retrieval/v2/protocol.json --seed 20261126 --resamples 10000`, as v1 §6.


## Addendum A — campaign v2 index hashes (2026-11-26, after publication, before any held-out attempt)

Built after this file was committed (`c11d2b2`) with the sequence in §7 item 4a: `catalog-build
--protocol mcpbench-retrieval-v2 --held-out-after docs/benchmark/PREREGISTRATION-v2.md` and the
pinned CPU embedder (`tools/embedder`, sockets refused) after a resource check (load 0.4, 23 GiB
available). Every tool vector and every development query vector is byte-identical to the
pre-publication v2 indexes; exactly three held-out query vectors were added per index. Index
`protocol_id` is `mcpbench-retrieval-v2`. No held-out task has been run.

| Index | index_sha256 | bytes | vectors_sha256 | queries |
|---|---|---|---|---|
| `catalog/scaled-v2/10.prod-index.json` | `d4e64b42ebcb980f53241f44e71cbb458c8035e9d88187190a6e412fe58bd00e` | 76623 | `6fd71d8ba1a06de07a0c67fc12ad5e506a7dad8a8cf9be2f04eab5b4cc260abf` | 7 |
| `catalog/scaled-v2/100.prod-index.json` | `facf54ea8b64f45f79061647c9e65019c0c8d832c808c732d1bf93fa66cccd42` | 485727 | `09b9eab501904ace47ad9fe9e488a3292d1d812ef27ca3fd18df5d1f6b570262` | 7 |
| `catalog/scaled-v2/1000.prod-index.json` | `52735286f64c958fe35dc21c16cbc3772c9b3e44ffe824097d089f1681eaf37f` | 4551694 | `70db893de920db34aecd07e2914980ad0f9c9b654d950bc13368b55ac5e34f90` | 7 |

The campaign runner (`scripts/t051-campaign/run_t051.py`) refuses to start unless these exact
hashes match the committed indexes and each index manifest holds the three held-out v2 queries:

<!-- campaign-indexes
{"catalog/scaled-v2/10.prod-index.json": "d4e64b42ebcb980f53241f44e71cbb458c8035e9d88187190a6e412fe58bd00e", "catalog/scaled-v2/100.prod-index.json": "facf54ea8b64f45f79061647c9e65019c0c8d832c808c732d1bf93fa66cccd42", "catalog/scaled-v2/1000.prod-index.json": "52735286f64c958fe35dc21c16cbc3772c9b3e44ffe824097d089f1681eaf37f"}
-->

Campaign manifest (frozen after Addendum A, commit `3418a85`): `docs/benchmark/campaign/t051-v2.json`,
canonical hash `77172ac8d70f2e7a23cb521e58c3d0bc4dc7592dd58ba4ec23d2cae03e0e5784`, 270 attempts
`run-t051-001…270`, P2 frozen-settings hash `6cda5692…` recorded as `hosted_config_hash`.

- **Deviation 1 (2026-11-26, before any attempt launched; BUG-081).** The first campaign start
  refused `run-t051-001` before launch: the hosted runtime manifest schema accepted only v1 index
  paths, so every ranked v2 attempt would have been refused. No run directory, model call or
  spend; the runner was stopped. The schema pattern now admits `catalog/scaled-v2/` (contract-only
  change; agent, MCP server, grader, tasks, indexes, settings and analysis unchanged; the
  evaluator image digest changes because it copies `contracts/`). Attempt 1 is not started and
  runs first on resume, in manifest order.
- **Deviation 2 (2026-12-01, after 12 of 270 attempts; BUG-082).** The hosted evidence bundle
  embeds full ledger snapshots and exceeded the 1 MiB document cap, so it was not written for
  attempts 003, 008, 009, 010 and 011; those are comparison-invalid under the registered rule and
  are not re-run (a launched attempt is never re-run). Only `evidence/hosted-bundle.json` now has
  an 8 MiB cap (write, read and redaction); its contents, every other cap, agent, MCP server,
  grader, tasks, indexes, settings and analysis are unchanged. The evaluator image digest changes
  because it copies `eval/` and `observability/`. The OpenRouter key was also rotated after the
  previous one expired (same P2 profile, provider pin and ZDR). Attempts resume at 013 in manifest
  order.
- **Deviation 3 (2026-12-02, after 14 of 270 attempts; BUG-083).** On resume the host
  resource supervisor aborted run-t051-013 before launch (not started; it runs first on resume, in manifest order) and
  run-t051-014 after its grant was reserved but before the agent started (launched, no model
  call, comparison-invalid, not re-run), both on `swap_sustained` from an unrelated host service,
  which was then paused for the campaign. The spending ledger was keyed to the expired key, so
  no attempt on the rotated key could settle. Paid runs now use a new per-key ledger; the key-1
  ledger ($0.334 settled; run-t051-014's zero-call reservation left open) is retired read-only.
  The provider endpoint pin carries forward. Agent, MCP server, grader, tasks, indexes,
  settings and analysis are unchanged. Attempts resume at 013, then 015, in manifest order.
  run-t051-015 was later aborted the same way (launched, grant reserved, no model call;
  comparison-invalid, not re-run). Host swap was then emptied, and its grant was settled at $0
  from stable key usage (BUG-085). run-t051-016 was then aborted the same way after one model
  request (reply lost; settled at its proven $0.0001134; comparison-invalid, not re-run). Host
  `vm.swappiness` was then set to 1 for the campaign (runtime only) after emptying swap. Attempts
  resume at 017. qbittorrent was stopped (not only paused) to meet the 20 GiB admission RAM
  gate. run-t051-041 hit the 300 s child deadline and was quarantined before settlement; this is
  an ordinary task-timeout failure under the protocol. Its spend was settled from verified
  generation records plus stable key usage (BUG-086), and such settlements are now automatic.
- **Deviation 4 (2026-12-04, after all 270 attempts; BUG-087).** A post-hoc audit found the
  database oracle compared every draft invoice's line total with the v1 baseline constant
  (25000 cents), so the v2 draft task (3 x SVC-ADVISORY = 52500) could not pass: 19 attempts that
  created exactly the expected invoice were graded failures. The oracle now takes the total from
  the task literal. No inference was rerun: `scripts/t051-campaign/regrade_bug087.py` re-ran the
  fixed oracle on each attempt's saved agent-only snapshot, reproduced every other stored verdict
  exactly, and wrote `artifacts/exports/t051-v2-20261204-0616-regrade-bug087/` (19 verdict flips,
  18 new successes; run-t051-208 still fails on budget). Flipped rows never ran the replay
  verifier (it is skipped when the original fails), so they carry no verifier cost. The
  analysis was rerun unchanged (`artifacts/analysis/t051-v2-20261204-0616-regrade-bug087/`); the
  original export and analysis are kept. The corrected export is the primary result.

## Addendum B — T052 follow-up (2026-12-04, registered before any v3 index or attempt)

**Why.** The BUG-087-corrected T051 result (full context 27/27; ranked strategies 42–48 %) rests
on three tasks, and its only discriminating task was decided by whether retrieval exposed one
tool (`billing_list_customers`). Outcomes were deterministic at temperature 0. T052 is a narrow
test of that **exposure mechanism** on six more prompts: does ranked retrieval fail exactly when
no sufficient tool set is exposed, and does full context solve every task? It is not a test of
generalization to new data: the frozen fixture has two rows per table, so every task reuses the
same records.

**Tasks (held-out corpus v3).** Written before their split was computed and suffixed as for v2.
No embedding, retrieval or exposure computation was run on any v3 prompt before this addendum.
Disclosure: four families paraphrase earlier tasks with the same answers —
`launch-project-by-name` ≈ development `baseline-project`; `workshop-project-id` ≈ v1
`customer-project-id`; `refresh-project-timesheet-ids` ≈ v1 `find-advisory-timesheet`;
`draft-workshop-consulting-invoice` ≈ v1 `draft-workshop-invoice` (v1 held-out tasks are
development-only since campaign v2). Their prompts differ, and retrieval selects on prompt text.

A task's **sufficient sets** (frozen) are the real-tool sets with which it can be answered given
the tool schemas (`list_projects` returns customer IDs, `list_timesheets` returns project IDs
but not names); the first set is the direct route. They are the routes registered in advance and
may not be exhaustive: an H2 violation is decided by the tool path the attempt actually used, not
by the sets alone.

| Task | Kind | Sufficient sets | Answer |
|---|---|---|---|
| `launch-project-by-name-alt-b` | direct: one list tool | {list_projects}; {list_timesheets, get_project} | PRJ-7F3A |
| `consult-timesheet-by-minutes-alt-d` | direct: one list tool | {list_timesheets} | TS-8B4D |
| `longest-timesheet-project-id-alt` | direct: one list tool | {list_timesheets} | PRJ-9C2E |
| `workshop-project-id-alt-j` | implied lookup | {list_customers, list_projects}; {get_customer, list_projects}; {list_timesheets, get_project, get_customer} | PRJ-9C2E |
| `refresh-project-timesheet-ids-alt-b` | implied lookup | {list_projects, list_timesheets}; {get_project, list_timesheets} | TS-2E9A |
| `draft-workshop-consulting-invoice-alt-d` | implied lookup + write | {create_draft_invoice, list_customers, list_items}; {create_draft_invoice, get_customer, list_items, list_projects}; {create_draft_invoice, get_customer, get_project, list_items, list_timesheets} | CUST-002, 4 × SVC-CONSULT = 50000 |

Task file SHA-256 (the catalog-build held-out gate admits exactly these):

| File | SHA-256 |
|---|---|
| `eval/fixtures/heldout-v3/tasks/consult-timesheet-by-minutes-alt-d.json` | `b002ea7376e093a6172660704b04c09257ca5d6f9746482a587b786577323995` |
| `eval/fixtures/heldout-v3/tasks/draft-workshop-consulting-invoice-alt-d.json` | `a3cc7a3d1c030160078dd6c594f366fd83c3616d2c661361c5cb0a550292b8d1` |
| `eval/fixtures/heldout-v3/tasks/launch-project-by-name-alt-b.json` | `ce9b43b2753ccf2fa07bf0c8be7d515b287fb569aad00b05610550900f23deb0` |
| `eval/fixtures/heldout-v3/tasks/longest-timesheet-project-id-alt.json` | `da6c068241dcf0e6eddacafce5bb152f075818f7dbd28a53d6c13c9916952d36` |
| `eval/fixtures/heldout-v3/tasks/refresh-project-timesheet-ids-alt-b.json` | `8a19884ad66b00f751fb1ea771120a749974139ec63fff8b437478facbe5fb90` |
| `eval/fixtures/heldout-v3/tasks/workshop-project-id-alt-j.json` | `b4e3daf337b100a5408bd16719cb3cf6e6b666102716e2483f906a5fc44f32d0` |

**Design.** Catalog v2 at 1000 tools only; `full_context`, `semantic_top_k` k = 10 and
`hierarchical` k = 10 (the best ranked settings in T051); 6 tasks × 3 = 18 attempts
`run-t052-001…018`, one repetition shuffled with `random.Random(20261204 + 1)`; profile P2,
budgets, grader (with the BUG-087 fix), ledger and settlement exactly as T051. Runner
`scripts/t051-campaign/run_t052.py`.

**T052 index (new files only; every T051 file stays byte-identical).** With
TASKS="eval/fixtures/v1/tasks/*.json,contracts/v1/*task*.example.json,eval/fixtures/heldout-v2/tasks/*.json,eval/fixtures/heldout-v3/tasks/*.json"
and GATE="--protocol mcpbench-retrieval-v2 --tasks $TASKS --held-out-after docs/benchmark/PREREGISTRATION-v2.md":
`catalog-build embed-inputs --catalog catalog/scaled-v2/1000.snapshot.json $GATE --out artifacts/private/t052-build/1000.embed-inputs.json`;
`python -m tools.embedder.build --inputs artifacts/private/t052-build/1000.embed-inputs.json --out catalog/scaled-v2/1000.t052.prod-vectors.json`;
`catalog-build build --catalog catalog/scaled-v2/1000.snapshot.json --embedder prod --vectors catalog/scaled-v2/1000.t052.prod-vectors.json --out catalog/scaled-v2/1000.t052.prod-index.json --manifest catalog/scaled-v2/1000.t052.prod-index.manifest.json $GATE`;
then `catalog-build verify` on that index and manifest with the same flags. Every tool vector,
development query vector and held-out v2 query vector must equal `1000.prod-vectors.json`
(T051) exactly; exactly six v3 query vectors are added. The index hash goes in Addendum B2.

**Hypotheses (from the T051 audit).** H1: full context solves all six tasks. H2: a ranked attempt
succeeds if and only if at least one sufficient set is fully exposed (H2 is also tabulated by
the tool path the attempt actually used). H3: ranked strategies match full context on the
direct one-tool tasks and fall behind only where no sufficient set is exposed.

**Predictions (Addendum B2, before any attempt).** `scripts/t052-exposure` runs the production
selectors over the T052 index. For `semantic_top_k` it is the exact production selection; the
prediction is "pass" if a sufficient set is exposed, else "fail". `hierarchical` routing is a
model call, so its exposure is reported conditional on the router naming the domains of the
direct sufficient set.

**Analysis.** Descriptive only (6 tasks, one repetition; no significance claims): a task-level
table of outcome, exposure of each sufficient set, the tool path used, failure code, prompt
tokens and wall time; counts of H2 agreements and violations; predictions versus outcomes. The
standard `python -m analysis run --protocol contracts/retrieval/v2/protocol.json --seed 20261126
--resamples 10000` output is also produced. Comparison-invalid rows are reported with their cause;
agent timeouts are additionally reported as failures in a sensitivity line.

## Addendum B2 — T052 index and predictions (2026-12-04, after Addendum B, before any T052 attempt)

Built with the Addendum B commands after a resource check (load 0.6, 17 GiB available; the
embedder is a CPU MiniLM). The vectors file holds 1000 documents and 13 queries: all 1000 tool
vectors and all 7 earlier query vectors are identical to T051's `1000.prod-vectors.json`, and
the 6 added keys are exactly sha256 of the six v3 prompts. No tracked T051 file changed.

| File | SHA-256 | bytes |
|---|---|---|
| `catalog/scaled-v2/1000.t052.prod-index.json` | `24ce7df0822d08d9f25e73f762b2a679b0adb5c367da8178b73a7d8c26b99ca9` | 4576846 |
| `catalog/scaled-v2/1000.t052.prod-vectors.json` | `274fdbe2048acaefeedb2ea01d521addbc2a64a49db1eed172605057e992eeed` | 4220632 |

<!-- t052-campaign-indexes
{"catalog/scaled-v2/1000.t052.prod-index.json": "24ce7df0822d08d9f25e73f762b2a679b0adb5c367da8178b73a7d8c26b99ca9"}
-->

**Predictions** (`go run ./scripts/t052-exposure`; "exposed" = some sufficient set fully exposed):

| Task | semantic_top_k k10 (exact) | hierarchical k10 (if routed to the direct set's domains) | full_context |
|---|---|---|---|
| `launch-project-by-name-alt-b` | exposed → pass | exposed → pass | pass |
| `consult-timesheet-by-minutes-alt-d` | exposed → pass | exposed → pass | pass |
| `longest-timesheet-project-id-alt` | exposed → pass | exposed → pass | pass |
| `workshop-project-id-alt-j` | not exposed (no customer tool) → fail | not exposed → fail | pass |
| `refresh-project-timesheet-ids-alt-b` | not exposed (no list_projects / get_project) → fail | not exposed → fail | pass |
| `draft-workshop-consulting-invoice-alt-d` | not exposed (no list_customers / get_customer, no list_items) → fail | not exposed → fail | pass |

Predicted totals: full context 6/6; semantic 3/6; hierarchical 3/6 if it routes to the needed
domains (other routings can only change which tools are exposed, and are scored against the
sets). The run tests H1 (full context 6/6) and H2 (outcome follows exposure); a pass without a
sufficient set, or a fail with one, is reported with its tool path.

## Addendum B3 — T052 results (2026-12-05, after the run; descriptive)

All 18 attempts ran (runner exit 0, every grant settled, 18/18 comparison-valid, cost $0.27).
Export `artifacts/exports/t052-v3-20261205-0911/`; standard analysis `artifacts/analysis/t052-v3-20261205-0911/` (seed 20261126,
10 000 resamples). **All 18 Addendum B2 predictions matched.**

| Task | full_context | semantic_top_k k10 | hierarchical k10 (domains chosen) |
|---|---|---|---|
| `launch-project-by-name-alt-b` | pass | pass | pass (projects) |
| `consult-timesheet-by-minutes-alt-d` | pass | pass | pass (timesheets) |
| `longest-timesheet-project-id-alt` | pass | pass | pass (timesheets) |
| `workshop-project-id-alt-j` | pass | fail, budget_exhausted | fail, budget_exhausted (customers, projects) |
| `refresh-project-timesheet-ids-alt-b` | pass | fail, budget_exhausted | fail, budget_exhausted (projects, timesheets) |
| `draft-workshop-consulting-invoice-alt-d` | pass | fail, budget_exhausted | fail, budget_exhausted (customers, invoices, items) |

H1 (full context 6/6): supported. H2 (ranked outcome follows exposure of a sufficient set): 12/12
agreements, 0 violations; every pass used the direct route and every ranked failure lacked a
sufficient set. H3: supported — ranked strategies matched full context on the three direct
one-tool tasks and failed all three implied-lookup tasks. The hierarchical router chose the
needed domains in all six attempts; the misses come from within-domain ranking on the prompt,
which filled k = 10 with near-duplicates and same-domain tools ahead of the lookup tool. The
draft invoice passed under full context, confirming the BUG-087 oracle fix live. Full context
cost ~135–340 K prompt tokens per attempt versus 1.5–20 K for ranked strategies. Scope: six
prompts on a two-row-per-table fixture, one repetition; descriptive only.
