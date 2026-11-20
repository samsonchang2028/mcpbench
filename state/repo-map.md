# MCPBench repository map

Status authority: docs/TASK_GRAPH.md, current facts in state/CURRENT.md. Older
dated planning paragraphs retain history. Use task context before discovery.

- Go server/billing/DB access: cmd/billing-mcp/, internal/mcp/, internal/billing/,
  internal/store/. Per-request opaque token/role/expiry/run checks remain enforced.
- Go agent: cmd/agent/, internal/agent/, internal/ollama/; hosted adapter and strict
  accounting in internal/openrouter/, embedded contracts in internal/hosted/.
- Python trusted lifecycle: launcher/, eval/runner/, db/lifecycle.py, db/manage.py.
  Host-only hosted ledger launcher/hosted_ledger.py; hosted metrics eval/runner/hosted.py.
- Independent grading/reset: eval/grading/, eval/reset/. Frozen baseline corpus
  eval/fixtures/v1/ and oracle bytes must remain unchanged under T046.
- Wire contracts: contracts/v1/,v2/,hosted/v1/; explicit hosted runtime wrappers
  contracts/hosted-runtime/v1/. Registry/hashes in contracts/manifest.json.
- Infrastructure: compose.yaml, containers/, config/images.lock.json. Native
  Ollama is external/optional; no automatic replacement/fallback or public ports.
- Tests: db/tests/, tests/integration/, tests/security/,tests/telemetry/,
  tests/openrouter/,tests/hosted_runtime/. NewT046 independent tests reserved
  tests/security_fixtures/ in tester worktree; core fixture package in author lane.
- Evidence/reviews: state/reviews/,state/handoffs/. Runtime artifacts ignored under
  artifacts/; private auth/pgpass/config and journal/mcp-execution or verification
  must never be dumped. Read only explicitly released public evidence.

T001–T019,T021,T040–T043 accepted (24/46). T046 active, T020 waits it; remaining
runtime/provider/benchmark gates unchanged. No real hosted inference proved yet.
