# MCPBench v1 — Benchmark Workflow

One evaluation attempt crosses three areas: the trusted host control plane, the
`mcpbench` Compose project, and the services outside Compose (OpenRouter and the
local artifact store). The first live model is `openai/gpt-oss-20b` through
OpenRouter. Native Ollama is optional and not part of this flow.

![MCPBench v1 architecture and workflow](assets/mcpbench-workflow.svg)

## The seven steps

1. **admit + prepare seed** — the launcher checks resources, credits and budget,
   then asks the Python evaluator to create an isolated per-run database schema
   and verify its seed fingerprint.
2. **sanitized task + read-only key** — the launcher gives the Go agent a
   sanitized task and a read-only OpenRouter key. The agent has no database or
   grader credentials.
3. **choose tools to expose** — the agent asks the retrieval selector which tools
   the model may see: full context, semantic top-k, hybrid, or hierarchical.
4. **model turn over HTTPS** — the agent calls the pinned GPT-OSS-20B provider on
   OpenRouter (strict ZDR, no fallback). Returned tool calls are suggestions only.
5. **tool call → gateway → Billing MCP → PostgreSQL** — the agent validates the
   call and sends it through the gateway (`127.0.0.1:18081`). The Billing MCP
   re-checks permissions on every call and writes atomically, in integer cents.
6. **grade + reset** — the evaluator grades the database state, not the model's
   text, then performs a scoped reset.
7. **CSV/JSON export** — the evaluator writes JSONL events, snapshots, verdicts
   and exports to the local artifact store, for your own charts.

The Spend ledger in the control plane tracks the budget and resource monitor for
the whole run.

See [ARCHITECTURE.md](ARCHITECTURE.md) for trust boundaries and the settlement
lifecycle, and [OPENROUTER_MIGRATION.md](OPENROUTER_MIGRATION.md) for the hosted
model rules.

> **Status:** the deterministic slice (scripted agent, real PostgreSQL) and the
> offline hosted adapter, retrieval strategies and catalog scaling are built and
> tested. No hosted model call has run yet. OpenRouter credits are in place and
> the T044 probe is pending. The ARCHITECTURE.md text still describes the
> earlier Ollama-first design in places.
