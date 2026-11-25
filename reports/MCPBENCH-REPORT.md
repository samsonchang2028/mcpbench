# MCPBench: tool-exposure strategies under catalog growth — report

Status: **results filled 2026-11-25** from `scripts/t037-analysis/run_t037.sh` on the completed
T034 campaign (export `artifacts/exports/t034-v1-20261125-0426`, analysis
`artifacts/analysis/t034-v1-20261125-0426`, seed 20261124, 10 000 resamples; a second run at
04:36Z reproduced all 12 tables byte-for-byte). No winner is claimed.

**Headline.** With this model, no strategy completed any held-out task once the catalog grew
to 100 or 1000 tools (0 successes in 245 comparison-valid rows at those sizes across all
strategies). At 10 tools, success ranged from 25 % to 58 %, with wide, overlapping intervals.
Only one of 55 paired success comparisons has an interval excluding zero, and none supports a
winner claim. Full context cannot run at 100 or 1000 tools: every attempt overflowed the
8 192-token window.

## 1. Question

How do four ways of exposing MCP tools to a model compare on task success, tokens,
latency and cost as a synthetic billing tool catalog grows from 10 to 100 to 1000 tools,
when permissions, fixtures, model, settings and budgets are equal?

| Strategy | What the model sees |
|---|---|
| `full_context` | every authorized tool schema |
| `semantic_top_k` | top-k tools by embedding similarity to the prompt |
| `hybrid` | BM25 + vector scores fused by reciprocal rank (constant 60) |
| `hierarchical` | one routing call picks 1–2 of 5 domains, then their tools |

## 2. Setup (frozen; see `docs/benchmark/PREREGISTRATION.md`)

- Model `openai/gpt-oss-20b` via OpenRouter, pinned to `amazon-bedrock/eu-west-1`, no
  fallback, zero data retention; temperature 0, reasoning low, 8 192-token context,
  1 024 completion tokens, 8 model requests, 12 tool calls, 300 s per task.
- Tasks: three held-out families on one synthetic billing fixture — a draft invoice for a
  customer named in prose, a project-ID lookup, a timesheet-ID lookup. Real billing
  database (PostgreSQL), server-computed integer-cent money, idempotent writes, fenced
  per-run schemas, independent database oracle and answer grader.
- Catalogs: the 10 real tools; 100 and 1000 nest them among typed safe mock tools.
- Design: 90 cells per repetition (3 tasks × 3 sizes × full context + 3 ranked strategies
  × k ∈ {3, 5, 10}), r = 5 from the frozen pilot rule, 450 serial attempts in seeded
  random blocks. Every attempt is a row; nothing is re-run or dropped.
- Spend: host-verified against OpenRouter generation records and key usage, shared ledger,
  $10 cap (actual campaign estimate ≤ $0.11).

## 3. Pilot (development tasks only, never reported as a comparison)

72 attempts measured feasibility: p90 ≈ 137 s and ≤ $0.0002 per attempt; full context
overflows the 8 192-token window at 100 and 1000 tools; hierarchical routing failed every
attempt because the model sends one domain as a bare string (fixed by protocol amendment
v1.1 before registration).

## 4. Results

450 planned attempts, 450 rows, 450 settled grants; 371 comparison-valid. Invalid rows:
`evaluator_invalid` 41, `evaluation_missing` 22, `settlement_unverified` 15 (lost replies
settled from key usage only; see Deviation 5), `artifact_incomplete` 1. All are kept as
rows and counted as failures in the all-planned sensitivity set (`success.csv`).

### 4.1 Task success, comparison-valid rows (successes / valid, Wilson 95 %)

| Strategy | k | 10 tools | 100 tools | 1000 tools |
|---|---|---|---|---|
| full_context | — | 7/12 = 58 % [32, 81] | 0/0 (all 15 overflow) | 0/0 (all 15 overflow) |
| semantic_top_k | 3 | 6/14 = 43 % [21, 67] | 0/15 | 0/14 |
| semantic_top_k | 5 | 5/13 = 38 % [18, 64] | 0/15 | 0/13 |
| semantic_top_k | 10 | 2/8 = 25 % [7, 59] | 0/13 | 0/11 |
| hybrid | 3 | 4/14 = 29 % [12, 55] | 0/11 | 0/15 |
| hybrid | 5 | 4/14 = 29 % [12, 55] | 0/12 | 0/15 |
| hybrid | 10 | 3/9 = 33 % [12, 65] | 0/15 | 0/12 |
| hierarchical | 3 | 5/14 = 36 % [16, 61] | 0/15 | 0/12 |
| hierarchical | 5 | 4/13 = 31 % [13, 58] | 0/14 | 0/14 |
| hierarchical | 10 | 6/15 = 40 % [20, 64] | 0/15 | 0/14 |

By task at 10 tools: customer-project-id 34/36, find-advisory-timesheet 12/44,
draft-workshop-invoice 0/46. The invoice task never succeeded at any size; in graded
failures the model did not resolve the customer named in prose and stopped (for example
"missing a valid customer ID").

### 4.2 Paired differences vs `full_context` and between strategies

55 paired success cells (exact McNemar, seeded bootstrap): 35 inconclusive (interval includes
0), 18 with no valid pairs (full context at 100/1000), 1 interval excluding 0 (10 tools,
full_context − hybrid k=5 = +0.36 [0.09, 0.64], McNemar p = 0.125). With many comparisons and
no multiplicity adjustment, this is descriptive, not a winner claim. `paired_cost.csv` and
`paired_latency.csv` give the same layout for cost and wall time.

### 4.3 k sensitivity

At 10 tools, larger k did not reliably help: semantic_top_k fell from 43 % (k=3) to 25 %
(k=10, with 7 of 15 rows overflowing or otherwise invalid); hierarchical rose from 36 % to
40 %; hybrid was flat. At 100 and 1000 tools, every k gave 0.

### 4.4 Tokens, latency, cost (10 tools, comparison-valid)

Mean host-verified cost per attempt: full_context 166 698 nano-USD; ranked strategies
95 272–177 972 nano-USD, rising with k for semantic_top_k and hybrid. Median task wall time:
full_context 24.1 s (p90 32.6 s); ranked strategies 17.1–24.8 s. Campaign total $0.0426181.
Energy and compute-per-success are reported as unavailable (`unavailable.csv`).

### 4.5 Failure modes at scale

Retrieval usually exposed some real tools (selection traces), but the model rarely used them
correctly. At 100 tools real tools executed 5 times; at 1000 tools never. Proposed real-tool
calls failed client-side argument validation (100: 58, 1000: 48), and the model often chose
plausible generated distractors (for example `billing_list_active_projects`), which return a
fixed mock result (100: 64, 1000: 20). The argument validator and real tool schemas are
identical at every size (checked), so this is model behaviour under a larger, noisier tool
list, not a harness difference. Context overflow: 61 rows at 100/1000, 24 at 10.

### 4.6 Sensitivity: all planned attempts

Counting every planned attempt (invalid rows as failures) changes no conclusion: at 10 tools
full_context 7/15 = 47 %, ranked strategies 2–6/15; 0/15 for every cell at 100 and 1000.

### 4.7 Concurrency (T036)

Maximum concurrency is 1 by construction. Isolation checks (see
`docs/benchmark/T036-CAPACITY-REVIEW.md`): a second launch while the first holds the gateway
port fails closed and is quarantined while the first passes; a second ledger open fails
`hosted_ledger_unavailable` with the ledger unchanged; per-run schemas are separate and
completed runs are cleaned. One gap: the quarantined launch's registry row stays `executing`
until its token expires instead of being sealed.

## 5. Deviations and infrastructure defects

- Protocol amendment v1.1 (single-string `domain_ids`), before registration.
- Preregistration Deviation 1 / BUG-072: read-task `record_ids` were never filled, so every
  read answer before 2026-11-23 was graded wrong; fixed before any held-out attempt.
- Deviations 2–5 (campaign stops and resumes, none re-running or dropping an attempt):
  mixed lost/settled replies after attempt 5 (BUG-073); finalize deadline at 1000 tools and a
  DNS crash in the credit check after attempt 27 (BUG-074/075); quadratic ledger verification
  pushing agent start past its 60 s freshness bound at attempt 167, about 7 h down (BUG-076/077);
  a 42-minute provider endpoint outage that refused 25 attempts before launch (Deviation 5).
  Pre-launch aborts with no grant ran later under the explicit not-started rule (BUG-078):
  attempts 15, 28, 111, 274, 275 and 278–300. Notes on specific rows: 11, 27 quarantined but
  graded (valid); 77, 167 `evaluation_missing` (167 settled at $0, agent never started); 172
  complete despite a monitor error at exit.
- Infrastructure defects found while bringing up the paid path and the pilot
  (`docs/BUGS.md` BUG-058…072), each fixed with a regression test; affected attempts are
  retained, never re-run. Notable: per-run ledgers vs key usage (059), lagging generation
  records (063), missing MCP trace quarantining tool-free runs (069), 1000-tool finalize
  timeout (070).

## 6. Limitations

Three tasks on one small synthetic fixture; one model and one provider endpoint whose
region is request-pinned, not proven (records report `data_region: global`); scaled
catalogs are generated mocks around 10 real tools; no energy metering; serial execution
only; many comparisons with descriptive intervals and no multiplicity-adjusted claims.

## 7. Reproduction

```sh
scripts/t037-analysis/run_t037.sh          # export v2 + preregistered analysis
python -m eval.fixtures.heldout              # held-out corpus checks
python scripts/t034-campaign/run_t034.py verify   # index hashes vs Addendum A
make check                                   # offline suites
```
