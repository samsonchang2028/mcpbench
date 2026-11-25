# MCPBench campaign preregistration (T039)

Published 2026-11-23 at commit `1d3b3e3170afc56644124b08b54b38e250cea3c7`, before any held-out
task was run, debugged, embedded into an index or used for any choice. Committing this file is
the publication. Anything not fixed here is decided by the frozen protocol
(`docs/benchmark/RETRIEVAL_PROTOCOL.md`, protocol v1 plus amendment v1.1) or reported as a
deviation. Addendum A (index hashes) is appended after publication and before the first
held-out attempt, as the protocol requires.

## 1. Question

How do four MCP tool-exposure strategies (full context, semantic top-k, hybrid BM25 + vector,
hierarchical domain routing) compare on task success, tokens, latency and cost as the tool
catalog grows from 10 to 100 to 1000 tools, with equal permissions, fixtures, model, settings
and budgets? No winner is assumed.

## 2. Frozen identities

| Item | Value |
|---|---|
| Model / route | `openai/gpt-oss-20b` via OpenRouter, `provider.only=[amazon-bedrock/eu-west-1]`, `allow_fallbacks=false`, `require_parameters=true`, ZDR, `data_collection=deny` |
| Provenance rule | generation `provider_name` = pinned endpoint's listed provider, successful final `endpoint_id` pinned (`9dd64d3e-4b3f-4cf0-b045-35a2c5e1c821`), host-verified settlement (BUG-059/063). The region is request-pinned and cannot be proven (records report `data_region: global`). |
| Hosted settings | `HostedConfig` frozen-settings hash `b823f5a5c361a8ea4b99099692af7d75165753fffa26308b6899c6a9b0d1f911` (context 8192, completion 1024, reasoning low, temperature 0, 8 model requests, 12 tool calls, 1 transient retry, 120 s per call, 300 s per task) |
| Protocol | `contracts/retrieval/v1/protocol.json` sha256 `b103edbf88fbf587ff23365969ea9be2d48089f36de3bb309c807b78c69e2445` + amendment v1.1 (single-string `domain_ids`, commit `0c3a013`) |
| Embedder | production `sentence-transformers/all-MiniLM-L6-v2` pin, config sha256 `bfefeccb7abaadf81c859321491b344c269e3739f62abfe400481a2fc5afaba5`; query vectors precomputed, lookup-only in the agent |
| Catalogs | 10: `contracts/v1/catalog.json` sha256 `64e6b0ec54b2242747373ef1a567d9ec8c59f033f47c02afbe715d184a31ae36`; 100: served catalog `5a8fadd425cb66c75785cc179d51f72bf48e9bf13b9dbc64b2b632c95ba3ee53`; 1000: served catalog `434f2f926c197680ffc5632d16291ec579c1a3b80ede184dcea38eae2ad6ca66` (scaled catalogs nest 10 ⊂ 100 ⊂ 1000; extra tools are typed safe mocks) |
| Fixture | `eval/fixtures/v1/fixture.json` sha256 `d44eb33a0fbdb08b735af1b159bd67a1bbbd262ff31e0bddcc9c175ede8b5c15` (synthetic; seed hash `8303fb14…`) |
| Held-out corpus | `eval/fixtures/heldout-v1/manifest.json` sha256 `e274aa29727ebaf7b0c2ac96adf537687f45cafa030929002d2b17a346b977f0` |
| Campaign manifest | `docs/benchmark/campaign/t034-v1.json` sha256 `1c2bc6780d5e2147ce9ae8ba778e8f35a5e6fec907c9d873bb648042f842e351` (canonical hash `b3e73cd3bf98489393e91d074ebd88dbda978585e2e5cb9088a34725ec6beebc`) |

## 3. Tasks (held-out, hash-assigned)

Three new families, split `held_out` by `split_for` (salted SHA-256 rule), on the frozen fixture,
with the same principals, permitted tools and budgets as their development counterparts. Every
expected answer is re-derived from the seed by independent predicates (`eval/fixtures/heldout.py`).

| task_id | kind | file sha256 |
|---|---|---|
| `draft-workshop-invoice` | draft invoice, drafter, 10 tools | `9d9f37fb7d0c76ea35d3079ce35b226eccdaacb98d5e826ed5b3d25a80a998be` |
| `customer-project-id` | read project ID, reader, 9 tools | `43ff48e7cff02d1362822ca7863a1cbd7eeacf1e340dbee3942c2b0873cc08ad` |
| `find-advisory-timesheet` | read timesheet IDs, reader, 9 tools | `fcacd2fc3a26eacf46a649ee576374c90c3193a81c44bfa4641bfeb29ffcd5d7` |

Limitation registered now: three tasks on one small synthetic fixture. Results describe these
tasks, not billing work in general.

## 4. Design and counts (T026 attempt-count rule)

- Cells per task and catalog size: `full_context` (no k) + `semantic_top_k`, `hybrid`,
  `hierarchical` at k ∈ {3, 5, 10} = 10 configurations; × 3 sizes × 3 tasks = **90 cells**.
- Rule inputs from the T033 pilot (development only): per-attempt wall-clock p90 = 137 s
  (median 106 s, 70 start-to-start gaps); per-cell spend p90 ≤ $0.000196 (hierarchical's pilot
  cost covered only its failing routing call, so the largest p90 of any strategy at the same
  size is used for it). Safety factor 1.25 → 171 s and ≤ $0.000245 per attempt.
- Window: 24 h wall-clock (user, 2026-11-23); spend bound: key remaining $4.9933437.
- r = largest value in [3, 10] that fits both: 24 h / 171 s = 505 attempts → **r = 5**
  (450 attempts, est. 21.4 h, est. spend ≤ $0.11). Secondary k values are therefore kept.
- **Order:** 5 blocks (one per repetition); each block contains every cell exactly once,
  shuffled with `random.Random(20261124 + block)`; serial execution in manifest order; run IDs
  `run-t034-001…450`. Every attempt gets a fresh 60 s resource admission and its own reset,
  isolated database schema and fenced lifecycle.

## 5. Execution rules and exclusions

- Every planned attempt is a row. No attempt is re-run, replaced or dropped. Quarantined,
  timed-out, overflowed or interrupted attempts are retained with their reasons.
- A held grant is reconciled only through the host verifiers (`reconcile_attempt.py`,
  `reconcile_lost.py`) before the next attempt; nothing is spent around a blocked ledger.
- **Analysis set:** rows with `comparison_valid = true` (evaluator verdict, host-verified
  settlement live or late, frozen-config match, verified routing, complete trace).
- **Stop rule:** the campaign stops and is documented (never silently patched) if (a) remaining
  key budget falls below the remaining estimate, (b) an infrastructure defect invalidates
  more than 10 % of a block, or (c) a provider or route change makes the pin unverifiable.
  Resuming after a fix requires a dated, versioned amendment here; completed rows stay.
- No held-out prompt, answer or trace is used for any implementation, prompt, k or index
  choice. A leaked held-out task is retired and reported, never replaced.

## 6. Analysis plan (T037)

- **Primary:** task success per strategy × catalog size at k = 5, with Wilson 95 % intervals
  over comparison-valid attempts, and paired differences against `full_context` on shared
  (task, repetition) pairs with percentile bootstrap 95 % intervals (seed 20261124,
  10 000 resamples, per-cell seeds `sha256(seed:key)[:16]` as implemented in `analysis/`).
- **Secondary:** k sensitivity (3/5/10) per ranked strategy; prompt/completion/reasoning
  tokens, model calls, wall-clock latency and host-verified cost (medians, paired median
  differences); context-overflow and failure-code rates by cell; routing outcomes for
  hierarchical.
- **Sensitivity:** the primary table recomputed counting every non-comparison-valid attempt
  as a failure.
- **Interpretation:** descriptive. No strategy is called better unless its paired 95 %
  interval excludes zero, and even then only for that task set, catalog size and model.
  Many comparisons are made; no multiplicity-adjusted claims are offered. Energy is not
  metered; region is request-pinned, not proven.

## 7. Deviations

None at publication.

- **Deviation 1 (2026-11-23, before any held-out attempt; BUG-072).** A development-only
  check after Addendum A showed the agent never filled `final_answer.record_ids`, so every
  read task was graded a wrong answer regardless of the reply. Fixed in the agent (identical
  for every strategy): with no saved draft, `record_ids` are the business IDs in the final
  answer text that the agent received as a `*_id` value in a successful tool result during the
  run. The grader, tasks, budgets and analysis plan are unchanged. Found and verified on
  development tasks only; no held-out prompt, trace or result was used.


## Addendum A — campaign index hashes (2026-11-23, after publication, before any held-out attempt)

Built after this file was committed (`8b191ea`) with the `--held-out-after
docs/benchmark/PREREGISTRATION.md` gate in `catalog-build` and `tools/embedder`, which admit a
held-out task only when its file SHA-256 above is registered here. Pinned packages from
`uv.lock` (group `embed`) after a fresh resource admission; the build ran with sockets refused.
Every tool vector and every development query vector is byte-identical to the pilot indexes;
exactly three held-out query vectors were added per index. No held-out task has been run.

| Index | index_sha256 | bytes | vectors_sha256 | queries |
|---|---|---|---|---|
| `catalog/v1/ten-tool.prod-index.json` | `f16230605887b1726595b3728fd29234522d8200a3df10d81b1b78ac6697e453` | 75170 | `30fdeadb21927d4af2d98f6d5da2e1ffb00dcd554875144bb3df285e52c2c3c2` | 7 |
| `catalog/scaled/100.prod-index.json` | `33297aa8a5367081dd06e80ba931505e4f0e7c34f901eda86b85e1f09deb3d9b` | 481070 | `db7538f45f33bc846d5a69ac4828d9b45bf0f569227f6f00a1318cbf74804fde` | 7 |
| `catalog/scaled/1000.prod-index.json` | `88836dbf3ce925e90c83c3c66ff8849171538a531a1946c32dcdb496e4a1991d` | 4534630 | `f087f4581b4761ee621f0fe2aee7e3d13ba78f5b8fd194c8bbce481b02270904` | 7 |

The campaign runner (`scripts/t034-campaign/run_t034.py`) refuses to start unless these exact
hashes match the committed indexes:

<!-- campaign-indexes
{"catalog/scaled/100.prod-index.json": "33297aa8a5367081dd06e80ba931505e4f0e7c34f901eda86b85e1f09deb3d9b", "catalog/scaled/1000.prod-index.json": "88836dbf3ce925e90c83c3c66ff8849171538a531a1946c32dcdb496e4a1991d", "catalog/v1/ten-tool.prod-index.json": "f16230605887b1726595b3728fd29234522d8200a3df10d81b1b78ac6697e453"}
-->

- **Deviation 2 (2026-11-24, campaign stopped after attempt 5; BUG-073).** Attempt
  `run-t034-005` mixed two settled replies with one lost reply; no reconciliation path
  accepted that mix, so the runner stopped on a blocked ledger as designed. The host-side
  reconciler was extended (each generation verified exactly as in settlement; the stable
  key-usage delta must lie in [verified charges, grant]) and attempt 5 settled at exactly its
  two verified charges ($0.00007897; the lost reply was not billed). No attempt was re-run,
  dropped or reordered; agent, evaluator, grader and images are unchanged; the campaign
  resumed at attempt 6. Stop rule (b) was not triggered (one attempt affected, retained).
- **Deviation 3 (2026-11-24, campaign stopped after attempt 27; BUG-074, BUG-075).** The
  launcher and the ControlChain contract held each post-agent evaluator container's host wall
  clock (including container start and teardown) to the 5 s per-operation timeout. At catalog
  size 1000, 3 of 8 finalize steps took 5.24-6.02 s (sizes 10/100: at most 4.0 s), so
  `run-t034-011`, `-012` and `-027` were quarantined *after* grading and host-verified
  settlement. That defect is catalog-size-correlated and on course to invalidate more than
  10 % of block 1, so stop rule (b) applies. Fix: the host wall-clock check uses the same
  10 s step allowance the transport already gave settle-grade/finalize (BUG-070);
  `operation_timeout_ms` still bounds each operation inside the evaluator. Separately the
  runner exited on a transient DNS failure (`gaierror`) in its pre-launch credit check,
  before attempt 28 was admitted or reserved; that check now retries transport errors (10 ×
  30 s) and still fails closed on any other error. Attempts 1-27 keep their recorded
  outcomes (11, 12, 27 stay quarantined; for 15 see the correction below);
  nothing is re-run, dropped or reordered. Agent, evaluator and grader code and the frozen
  settings are unchanged; the evaluator image digest changes only because it copies
  `contracts/`, whose ControlChain rule runs on the host launcher alone (per-attempt
  digests are in each `journal/transport.json`). Analysis reports the analysis set and the all-attempt sensitivity
  set; rows before and after this fix are distinguishable by order (≤ 27 / ≥ 28).
  *Correction (2026-11-24):* attempt 15's first try (plan `t034-20261124-0159`) was killed by
  the swap supervisor during pre-launch evidence collection (02:00:06Z): no run directory, no
  ledger reservation, no model call. The runner resumes by skipping only attempts that have a
  run directory, so at the 02:39Z resume it executed attempt 15 for the first time (plan
  `t034-20261124-0241`, settled $0.0000694), after attempt 27 and before 28. No attempt ran
  twice. Rule made explicit: a pre-launch abort with no run directory and no grant is *not
  started* and runs on resume; its order index is unchanged, its execution position is noted.
- **Deviation 4 (2026-11-24, campaign stopped after attempt 167; BUG-076, BUG-077).** Opening the
  shared ledger re-validated every historical snapshot (each holds all grants), so cost grew
  quadratically: about 14 s per open at 260 grants, several opens per launch. The delay between
  the admission key check and agent start grew from about 10 s (attempt 1) to more than 60 s, the
  agent's frozen key-freshness bound, so `run-t034-167`'s agent rejected its invocation before
  creating a model client (exit 2, no output) and the runner stopped on the held reservation at
  09:50Z. Fixes: (1) the ledger keeps a verified-prefix cache of per-row (sequence, hash,
  SHA-256 of the stored bytes); rows byte-identical to fully verified rows skip re-validation,
  any changed or removed cached row fails closed, and new rows are fully verified (open:
  13.9 s → 0.13 s); (2) `reconcile_unstarted.py` settles at exactly $0 a still-reserved grant
  whose agent exited non-zero with an empty output directory, when three stable key readings
  equal the prior settled total. Attempt 167 is retained as a failed, comparison-invalid row
  and settled at $0 (key usage = prior settled total = 22 036 770 nano-USD). The agent's
  freshness bound, the frozen settings and agent/evaluator/grader code are unchanged. The
  campaign was down for about 7 h; the remaining 283 attempts take about 11 h, so it
  finishes past the 24 h window (§ r rule). The window was the planning input for r, not a
  stop rule; r = 5 and all 450 attempts are kept. Before/after rows are distinguishable by
  order (≤ 167 / ≥ 168).
  Addenda (2026-11-25): two more pre-launch aborts with no run directory, grant or model call
  ran for the first time on a later resume under the not-started rule (28 on the 16:42Z
  invocation; 111 on the 16:46Z invocation, plan t034-20261124-1647): attempt 28's first try
  (plan t034-20261124-0243) failed `hosted_ledger_unavailable` because an operator read-only
  ledger inspection held the lock (executed at 16:43Z, 102 710 nano-USD); attempt 111's first try
  (plan t034-20261124-0610) hit a transient DNS `gaierror` during the evidence fetch.
- **Deviation 5 (2026-11-25, provider endpoint outage; no code change).** From 20:45Z to 21:27Z
  on 2026-11-24 OpenRouter's endpoint listing reported status −2 for the pinned
  `amazon-bedrock/eu-west-1` endpoint, so the compatibility gate refused attempts 274, 275 and
  278–300 (`hosted_endpoint_unavailable`, 25 attempts) before any grant, run directory or model
  call; 276 and 277 ran in a brief status-0 window. The runner continued to order 450 (03:06Z) and
  the 25 not-started attempts ran for the first time on the 03:07Z resume, finishing at 04:25Z.
  All 450 attempts have a settled grant; campaign spend $0.0426181 (ledger total $0.04960788 of
  the $10 cap). Analysis rule note: 15 rows settled by `reconcile_lost.py` (a lost reply proven
  only from key usage) carry no per-generation late-settlement proof and are comparison-invalid
  `settlement_unverified` under the pre-campaign export rule, which is applied unchanged.
