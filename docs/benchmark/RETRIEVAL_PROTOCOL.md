# Retrieval comparison protocol v1 (T026)

Status: frozen 2026-11-20 as `mcpbench-retrieval-v1`, **before any live strategy
data exists**. No semantic, hybrid or hierarchical attempt has run; no strategy
result, ranking quality or winner is known or assumed. The machine-readable source
of truth is [protocol.json](../../contracts/retrieval/v1/protocol.json), validated by
[schema.json](../../contracts/retrieval/v1/schema.json) and
`contracts/retrieval_validate.py`, and pinned by SHA-256 in
`contracts/manifest.json` → `retrieval_v1`. If this prose and the JSON disagree,
the JSON wins and the disagreement is a defect to report.

Research question: how full context, semantic top-k, hybrid and hierarchical
selection affect success, latency, tokens, cost and reliability as catalogs grow
from 10 to 100 to 1000 tools. All four use identical principals and grants,
fixtures, tasks, model and settings, and total budgets.

Changing any frozen value creates a new protocol version, requires review, and
restarts the pilot on development data. The only values set later are the
production embedder (before T033, below) and the repetition count (at T039 by the
rule below).

## Splits and protected held-out

- Unit: task family, which is `task_id` with any trailing `-<digits>` removed.
  Paraphrases and numbered variants of a family share one split.
- New families: `held_out` iff `int(sha256("mcpbench-retrieval-v1-split:" + family)[:8], 16) % 10 < 3`,
  otherwise `development` (about 30% held out). This is implemented as
  `retrieval_validate.split_for`.
- Families already recorded in a frozen contract or observed in any run
  (`draft-invoice`, `read-project` and the baseline/smoke tasks) stay
  development-only, whatever their hash gives.
- An assignment never changes after it is written into a task's `split` field.
- Held-out prompts, annotations and expected states remain evaluator-only. They
  are not used for the pilot, k/fusion/prompt choices, debugging or index tuning.
  They become accessible only after T039 publishes `docs/benchmark/PREREGISTRATION.md`
  with its hashes. A held-out task that leaks (viewed, debugged or run before
  then) is retired and reported, never silently replaced.

## Query construction

- The query is exactly the `AgentRequest.prompt`, which is the task's user
  message, no more than 16384 bytes.
- Selection runs once, before the first agent model turn. The exposed tool set
  then stays fixed for the attempt.
- History is not used. Selectors reject non-empty history with
  `ErrHistoryNotAllowed`. The system prompt, assistant messages, tool results and
  evaluator annotations never feed retrieval, which also keeps tool output from
  steering selection.

## Authorization and metadata prefilter (all strategies)

Before any ranking, every strategy removes tools that are not in the matched
frozen catalog snapshot or whose `permission` is not granted to the principal.
Grants come from the trusted run mapping (`billing-reader`: `billing:read`;
`billing-drafter`: `billing:read`, `billing:draft`). Permissions are never inferred
from embeddings, scores or model output. Selection exposes schemas only; the MCP
server still enforces authorization on every call.

The prefilter is identical across strategies. The hybrid strategy's
"authorization/metadata filter" is this shared prefilter. V1 adds no
query-derived metadata heuristic, so hybrid differs from semantic top-k only by
keyword fusion.

## Text, tokenizer and keyword scoring

- Tool document: `name`, `domain`, `description` and the top-level input property
  names (bytewise ascending, space-joined), joined by newlines
  (`retrieval.ToolDocument`).
- Tokenizer `mcpbench-lex-v1`: Unicode simple lowercase; tokens are maximal runs
  of Unicode letters or digits (so `billing_list_customers` gives `billing list
  customers`). No stopwords and no stemming (`embed.Tokenize`).
- BM25 uses k1 = 1.2 and b = 0.75 (stored as `k1_milli` 1200 and `b_milli` 750
  because canonical hashes forbid floats), with IDF `ln(1 + (N - df + 0.5)/(df + 0.5))`.
  N, df and average document length come from the full frozen catalog snapshot.
  Only the authorized candidates are scored. Candidates with BM25 score 0 are
  left out of the keyword list.

## Vector scoring and embedders

Cosine similarity of L2-normalized vectors, with the same embedder for query and
tools. A zero vector scores 0. The index is in-process only. No vector database
service is used.

`embed.Embedder` exposes `Identity()` (model ID, version, dimension,
normalization, config SHA-256) and `Embed(ctx, texts)`. An index built under one
`config_sha256` is stale under any other.

**Development embedder (frozen, tests/development only):** `mcpbench-dev-hash` v1,
256 dimensions. Its features are word unigrams (`w:` + token) plus padded
character trigrams of each token (`c:` + trigram of `^token$`). Each feature
hashes with FNV-1a 64; the bucket is `hash % 256` and the sign is hash bit 63.
Weights are raw counts, followed by L2 normalization. It uses only the standard
library and is deterministic. Config SHA-256:
`992bfcf30c654438f3130fae1feb35ff2e82d1829f513570786c49c8fe6ed2f6`. It is lexical, not
semantic, so results produced with it must never be reported as semantic-strategy
findings.

**Production embedder: UNRESOLVED pinned parameter.** It must be resolved, reviewed
and recorded in `protocol.json` (model ID, version, dimension, normalization,
digest, config SHA-256) before T033. Candidates:

| Candidate | Dim | Tradeoffs |
| --- | --- | --- |
| `nomic-embed-text` (v1.5) via local Ollama | 768 | Strong general retrieval, long context. Needs `search_query:`/`search_document:` prefixes (part of config). About 270 MB pull. |
| `all-minilm` (MiniLM-L6-v2) via local Ollama | 384 | Smallest and fastest on CPU-only Node 1. Short 256-token window. Weaker quality. |
| `mxbai-embed-large` via local Ollama | 1024 | Highest expected quality of the three. About 670 MB, with slower CPU indexing and querying. 512-token window. |

Every local candidate requires a gated pull under the `IMPLEMENTATION_PLAN.md`
resource/connectivity gate, a protected model-storage check (T001), and review
of the native Ollama change. It must not unload another workload's model. A
hosted embedding API would add spend to the $10 ledger and need provider/ZDR
verification. It is not a listed candidate.

## Strategies

| Strategy | Exposure (after prefilter) | Per-task charged cost |
| --- | --- | --- |
| `full_context` | Every authorized schema, untruncated, in tool-ID order (all scores tie at 0) | none beyond schema tokens |
| `semantic_top_k` | Top k by cosine | 1 query embedding |
| `hybrid` | Top k by RRF over BM25 and vector lists | 1 query embedding + BM25 |
| `hierarchical` | Routing call selects domains, then top k by cosine within them | 1 routing model call + 1 query embedding |

- **k:** grid {3, 5, 10}, primary **k = 5**, the same for all three ranked
  strategies. When k is at least the candidate count, every candidate is exposed
  in ranked order. That is still that strategy, with its costs charged, not full
  context. Secondary k values run only if the T039 rule affords them.
- **Fusion:** RRF, `score = Σ 1/(60 + rank)`, with 1-based ranks after tie-breaking.
  The two lists (BM25, vector) have equal weights and are summed in that order.
  The vector list includes all candidates; the BM25 list omits zero scores.
- **Hierarchy:** two levels (domain, then tool), with each tool's domain taken from
  its catalog `domain`. The core domains are `customers`, `invoices`, `items`,
  `projects` and `timesheets`, with descriptions in the JSON. T033 scaled
  catalogs declare any additional distractor domains (with descriptions) inside
  the catalog snapshot hash, before the pilot. Only domains containing at least
  one authorized tool are offered to the router.
  - Routing is **one** call to the same cohort model with the same settings. It
    uses the frozen system prompt, one `id: description` line per domain in
    ascending ID order, and a single `select_domains` tool that takes 1–2 domain
    IDs. Routing has no retries.
  - Output that is not exactly one valid call is invalid. That covers text
    answers, empty lists, more than two domains, duplicates, and unknown or
    unauthorized IDs. Invalid output fails the attempt as `retrieval_unavailable`
    (detail `domain_selection_invalid`), with no fallback.
  - A valid but wrong domain is a normal outcome, visible as a recall miss.
  - The routing call counts against the **same** `model_turns`, context/output
    token, task-timeout and spend totals as agent turns. For example, the agent
    keeps 7 of 8 turns.
- **Tie rule (all strategies):** score descending, then tool ID bytewise ascending
  (`retrieval.Rank`). Scores are float64 and compared exactly.

## Catalogs

There are three sizes: 10, 100 and 1000. The 10-tool catalog is
`contracts/v1/catalog.json`. T033 generates the 100- and 1000-tool catalogs
deterministically as strict supersets. Every required tool lives in the core 10.
Each distractor has a sandboxed implementation or a typed safe mock, and T033
registers schemas and hashes before exposure. The tasks are the same at every
size. Full-context context overflow at large sizes is an outcome, never
truncation.

## Budget equality

All strategies run under one cohort budget object (same hash). Routing, query
embedding, ranking, model turns, retries and tool calls are all charged per task
inside the same totals. One-time index build time and memory are reported
separately and never hidden. Every selection emits a `SelectionTrace`/`CostTrace`
recording candidates, denied count, exposed IDs, scores, embedder/index hashes,
embedding calls, routing model calls, tokens and duration.

## Missing index, stale index and no fallback

A missing index, an unavailable embedder, or an index whose catalog or embedder
hash differs fails the attempt explicitly, as `retrieval_unavailable` or
`index_stale`, before the first agent turn. There is **never** a silent
full-context fallback. Such attempts are retained, count in that strategy's
success denominator, and are reported separately as reliability outcomes.

## Pilot (T033) and attempt-count rule (registered at T039)

- **Pilot:** development split only. Every strategy runs at catalog sizes
  10/100/1000 with k = 5, 2 attempts per (task, strategy, size). It measures
  context overflow, failures, per-attempt spend/latency/tokens and host pressure.
  It may set only the repetition count. Its results are never reported as a
  comparison.
- **Rule:** the repetition count r is the same for every strategy and lies in
  [3, 10]. Each attempt's cost is estimated as the pilot p90 per-attempt
  spend/wall-clock for its cell, multiplied by a safety factor of 1.25. r is then
  the largest value whose total campaign estimate fits both the remaining spend
  and the wall-clock window. If even r = 3 does not fit, the secondary k values
  are dropped first. If it still does not fit, the decision escalates to the
  user, and no strategy or catalog size is cut automatically.
- T039 registers final counts, seeds, counterbalanced order, exclusions and
  hashes before any held-out access.

## Implementation surface (T027)

`internal/retrieval` provides `Selector`, `Request`, `Selection`, `CostTrace`,
`Prepare` (validation and prefilter), `Rank`, `ToolDocument`, `FailureCode` and
`FullContextSelector`. `internal/retrieval/embed` provides `Embedder`, `Identity`,
`Tokenize` and `Dev`. `internal/retrieval/retrievaltest.Run` is the common
contract that every strategy package must pass: authorized-only exposure,
deterministic order independent of catalog input order, a complete cost trace,
untruncated schemas, rejected history and invalid catalogs, and an explicit
`ErrMissingIndex` with no fallback. The live agent loop is not rewired yet.
When it is wired, full-context exposure order becomes tool-ID order, which is a
new cohort configuration.

## Implementation surface (T028)

`internal/retrieval/index` is the frozen in-process index (no vector database).
`Build(ctx, catalog, embedder, limits)` stores per-tool BM25 statistics (term
frequencies, document lengths, catalog-wide document frequencies and total
length) and the embedder's L2-normalized vectors, rejecting non-normalized or
wrong-dimension output. Serialization is canonical sorted-key compact JSON with
vectors as base64 little-endian float64; `index_sha256` hashes the body, which
records the catalog hash, a tools digest (ID, domain, description, input-schema
bytes), the embedder identity including `config_sha256`, the tokenizer and the
BM25 parameters. No permission or grant data is stored. `Load` returns
`ErrMissingIndex` for an absent file, `ErrStaleIndex` for another catalog or
embedder, and `ErrCorrupt` (an `ErrStaleIndex`) for any non-canonical or
tampered byte. Selectors call `Check(req.Catalog, identity)` per selection,
then `BM25Scores(query, candidates)` / `CosineScores(vector, candidates)`,
which return scores parallel to the authorized candidates from `Prepare`.
Two implementation readings of this protocol are recorded here: repeated query
terms are summed with multiplicity, and the IDF is computed with `math.Log1p`.

`cmd/catalog-build` resolves the contract catalog into `catalog/v1/ten-tool.snapshot.json`
(`catalog_sha256` = contracts manifest hash, resolved input schemas with per-tool
hashes) and builds/verifies `catalog/v1/ten-tool.dev-index.json` with its
manifest. Input schemas must be object schemas that compile with local
references only. Limits default to 1000 tools, 64 KiB per schema and 4096
dimensions and may only be lowered. The committed index uses the lexical
development embedder and is not a semantic finding. Index memory measured after
fresh T007 admission is UNRUN.

Agent seam (post-T027): `internal/agent` now selects through a `Selector`. The
default `smoke3` exposure keeps the legacy three-tool list order unchanged;
`full_context_ten` is the explicit tool-ID-ordered cohort, chosen by trusted
launch configuration only. Contract gaps (need a version bump, not made here):
AgentRequest v1 has no exposure field and fixes `strategy` to the four protocol
names; Event v2 `retrieval.completed` has no strategy, score, cost-trace or
index-hash fields (the trace is published as `selection-trace.json` instead).

## Implementation readings recorded at integration (T029–T031, 2026-11-20)

These choices were made where the frozen protocol is silent. They are recorded
here, not changed in protocol.json; a protocol version bump is required to alter them.

- Check order (all ranked strategies): request validation (`Prepare`) runs before
  `index.Check`, so a malformed request reports `invalid_request` rather than
  `index_stale`. Both run before any embedding, scoring or routing call.
- Hybrid: zero-score BM25 documents are omitted from the keyword list (vector term
  only); embedder failure is `retrieval_unavailable` and counts one embedding call.
- Hierarchical routing: domain lines sorted by ID in the system message; single
  `select_domains` tool with `{"domain_ids":[...]}` (1–2 unique offered IDs). Any
  non-whitespace text beside the call is rejected (`domain_selection_invalid` →
  `retrieval_unavailable`). RISK: may produce spurious failures if the live model
  emits content beside its tool call; measure in the T033 pilot (development tasks
  only) before T039 registration, and change only by versioned protocol amendment.
  Over-budget/timeout routing → `budget_exhausted`; zero authorized domains →
  empty selection with no routing call.
- Strategy id constants: `full_context`, `semantic_top_k`, `hybrid`, `hierarchical`
  (see internal/retrieval).
- Contract v3 batch needed before T032: AgentRequest exposure field; Event v2
  `retrieval.completed` strategy/score/cost-trace/index fields; CostTrace
  `embedding_tokens`, per-list ranks and per-stage timings; native `context_tokens`
  4096 cannot fit ten-tool full context (hosted 8192 fits).

## Production embedder decision — 2026-11-20 (user approved)

No Ollama. The production embedder is a small local embedding model run in-process
(candidate: all-MiniLM-L6-v2 class, ~90 MB), pinned by exact model revision and
file hashes. Because the protocol freezes the query to the task prompt only, all
query vectors and catalog vectors are precomputed offline by one pinned build step
and stored in the hashed index; the Go agent loads them by query hash and never runs
a model at selection time. An unseen query hash fails as `index_stale` (no fallback).
The new dependency and one-time weight download require the T007 resource/connectivity
gate and are recorded in docs/DEPENDENCIES.md when selected. Embedding is free and
outside the $10 OpenRouter cap. Until built, only the lexical DEV embedder exists and
its results are never reported as semantic findings. Native-Ollama 4096 budget note
above is moot for the hosted-only plan.

## Agent wiring readings (T032-prep, 2026-11-20)

Recorded where protocol v1 is silent; protocol.json is unchanged.

- Labels: [contracts/v3](../../contracts/v3/schema.json) (AgentRequest v3 and
  Event v3 `retrieval.completed` with strategy, exposure, catalog size, k, scores,
  index/embedder pins, cost and per-strategy detail) and
  [contracts/hosted/v2](../../contracts/hosted/v2/schema.json) (HostedRequestV2:
  strategy enum plus the same retrieval pin; budgets byte-identical to hosted/v1).
  hosted/v1, v1, v2 and retrieval/v1 bytes are unchanged.
- Exposure stays trusted launch configuration (`cmd/agent run ... --exposure NAME
  [--index PATH]`). The pinned exposures `full_context`, `semantic_top_k`, `hybrid`
  and `hierarchical` require a request pin naming the same exposure; ranked ones
  bind k, the loaded index SHA-256 and the embedder config hash. A v1 request with
  a pinned exposure, or a v2/v3 request on `smoke3`/`full_context_ten`, is rejected
  before any connection or model call. `smoke3` (default) and the earlier
  `full_context_ten` cohort keep their Event v2 bytes; every pinned run writes a
  v3-only stream.
- Catalog identity: the request `catalog_hash` is the canonical hash of
  contracts/v1/catalog.json; indexes record its file SHA-256. The agent requires
  the canonical hash to equal its embedded catalog's (else `index_stale`, or
  `protocol_error` for full context) and passes the file hash to `index.Check`.
- Ranked strategies rank the embedded trusted snapshot (catalog/v1) and prefilter
  it by grants. The server listing must be exactly the permitted snapshot tools,
  byte-identical after canonicalization, else `index_stale`.
- A missing index is `retrieval_unavailable` and a stale one `index_stale`. Both are
  recorded as the run's failure on its event stream, never a launch error and
  never a fallback.
- Hierarchical routing is model call 1 (`model-1`) through the cohort caller. In the
  hosted path that is the same OpenRouter client, journal, per-call reservation and
  grant, counted among the 8 model requests. The call is marked standalone, so its
  provider reasoning never enters later turns. A reply without token counts is a
  routing failure. A dispatched routing call is counted in `AgentResult.counts` even
  when selection fails; a refused (not dispatched) call is not. Routing cost is the
  ledger's: `cost_nano_usd` stays null in the trace.
- Scaled catalogs (100/1000) are contract-labelled but not served: the agent accepts
  only `catalog_size` 10 until the MCP server registers the scaled mocks.
- Production embedder (EMB): ranked exposures accept the production indexes
  (`catalog/v1/ten-tool.prod-index.json`), and their events report
  `semantic_findings: true` with the registered production label. Development
  indexes still report `false`. Only development prompts have stored query
  vectors, so a held-out prompt fails as `index_stale` until the T039 index is
  built.

## Amendment v1.1 — hierarchical routing argument form (2026-11-23, user approved)

Evidence (development split only, before T039 and before any held-out access): all 18
hierarchical attempts of the T033 pilot failed routing, and three development diagnostics
(`artifacts/private/t039-diag-*`) classified the rejection value-free as
`malformed_arguments`, shape `object{domain_ids:string(single_token)}`: the live
`openai/gpt-oss-20b` (Amazon Bedrock) sends one domain as a bare string instead of a
one-element array. This is an argument-format mismatch, not a routing decision.

Amendment: `{"domain_ids": "<id>"}` is read exactly as `{"domain_ids": ["<id>"]}`. The string
must be non-empty with no surrounding whitespace; the ID is then checked as before (offered,
authorized, known), so e.g. `"invoices,items"` is `unknown_domain`. Every other rule is
unchanged: exactly one `select_domains` call, no text beside it, exactly one key, arrays of
1–2 unique IDs, no retry, no fallback. `protocol_id` stays `mcpbench-retrieval-v1` because no
index-, scoring- or catalog-relevant parameter changed; the amendment is identified by this
section and the code change (`internal/retrieval/hierarchical/route.go`, test
`TestSingleStringDomainAmendment`). Pilot results before the amendment are not reported as a
comparison (as for all pilot results).
