# MCPBench: tool-exposure strategies under catalog growth — report (DRAFT)

Status: **draft written during the T034 campaign.** Sections marked *pending* are filled
only from `scripts/t037-analysis/run_t037.sh` outputs on the completed campaign; nothing
here is a result until then. No winner is assumed.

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

## 4. Results — *pending T037*

- 4.1 Task success by strategy × catalog size at k = 5 (Wilson 95 %), comparison-valid set.
- 4.2 Paired differences vs `full_context` (bootstrap 95 %, McNemar exact).
- 4.3 k sensitivity (3/5/10) per ranked strategy.
- 4.4 Tokens, latency, host-verified cost.
- 4.5 Failure codes, context overflow, hierarchical routing outcomes.
- 4.6 Sensitivity: all planned attempts, invalid counted as failure.
- 4.7 Concurrency (T036): maximum 1 by construction; isolation check results.

## 5. Deviations and infrastructure defects

- Protocol amendment v1.1 (single-string `domain_ids`), before registration.
- Preregistration Deviation 1 / BUG-072: read-task `record_ids` were never filled, so every
  read answer before 2026-11-23 was graded wrong; fixed before any held-out attempt.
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
