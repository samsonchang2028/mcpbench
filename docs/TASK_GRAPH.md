<!-- Current access refresh supersedes historical snapshot/status prose below. -->
# MCPBench task graph

Current status (2026-11-25): 46 of 46 tasks DONE (T001–T046). T034 campaign complete (450/450 attempts, all grants settled, $0.0426); T036 isolation checks 1–3 PASS (check 3 after the registry seal); T037 analysis reproduced byte-for-byte by an independent V rerun; T038 report revised after the independent R review (see commit log). T041's reviewed
documentation is integrated at 95ba670. T042 final ingress correction ae5449f is integrated atd1b27f9 after independent
review/testing, including pre-call validation. T043 is DONE for offline implementation; T044–T045 remain WAITING. On 2026-11-19, scoped contract errata integrated at `05488af` after independent review and 91 passing checks; Final offline candidate `68c9a465` integrated at `e4dbf6a` after independent review and testing. The user subsequently authorized the two focused fixes.
The security repair is integrated at 41adcb2; reviewed UUID/metrics repairs are
integrated through 825380f, with independent tests through cf42679.
Runtime startup and paid calls remain gated. [OpenRouter migration](OPENROUTER_MIGRATION.md)
supersedes native-Qwen-first requirements for unfinished work: GPT-OSS-20B first,
strict ZDR/provider pinning, $10 aggregate initial cap, user-owned graphs.
T019 deterministic real
PostgreSQL/MCP/scripted-agent/Python evaluation passed, including expected failure,
replay, concurrency, timeout retry and exact reset. Source127e06a integrated
through ecd5d89 with independent R/V and runtime audit. T020 live proof DONE (1d961a8); T044 live probe WAITING on credits.
T046 implementation of the user-approved second-tenant fixture extension and subsequent live proof;
its false-pass P1 is resolved. T021 is DONE for functional actual v2 trace/summary
acceptance. Its completed diagnostic retains a resource flag and is excluded from
research comparisons. No gate is waived by the model change. Offline hosted
implementation T043 is DONE; actual hosted runtime/inference retain later gates.
Prior failures and quarantines remain preserved.
The older access observations below are historical.

Snapshot: 2026-11-07. Planning only; no implementation dispatched. This graph
supersedes the coarse P0–P7 task sequence in IMPLEMENTATION_PLAN.md; that file's
resource admission and stop conditions still apply. Its P0 labels are old phase
labels, not the priority ratings below.

## Offline-build split — 2026-11-20 (user goal: "dispatch and finish 22")

Root split code-building from live measurement so offline work proceeds in parallel
with the serial paid path (T044→T022→T023→T045). OFFLINE BUILD now permitted for
T024 (ten tools, unit/offline only), T026 (protocol frozen before any live strategy
data exists), T027, T028, T029–T031 (deterministic offline embedder for development;
production embedder is a T026 pinned parameter resolved before T033) and T035. Their
LIVE/measurement acceptance clauses (real PG, live runs, memory measurement, pilot)
keep original dependencies and remain WAITING. No vector database service; in-process
index only. Independent R/V waived by user for this round and recorded per task;
T032 fairness gate and T044/T022 paid-call gates are NOT waived.
Reservations: T024 .worktrees/T024; T026+T027 .worktrees/T026; T028 after T026 freeze.
T046/T020 remain with their existing owner; root does not touch those lanes.

Progress (root, 2026-11-20; independent R/V waived by user, offline checks only):
- T043 follow-up repairs e100aec: host-proof-gated settlement, example-hash receipt
  rejection, key-material scan, Go hardening. All Go + 343 Python PASS.
- T045 OFFLINE BUILD DONE 7e303fa: eval/export CLI, frozen run plan, data dictionary;
  15 tests PASS. Live collection over real attempts remains WAITING on T023.
- T024 OFFLINE BUILD DONE 2cc0d84: ten tools executable via MCP, read ACLs, keyset
  cursors; all Go PASS, frozen hashes unchanged. Real-PG read-SQL validation UNRUN.
- T026 DONE (protocol frozen before any live strategy data) 9fdf0dd; T027 OFFLINE
  BUILD DONE 3fba8aa. Production embedder OPEN: resolve before T033 (gated pull).
- Dispatched: T028 (.worktrees/T028), agent selector seam (.worktrees/T027-seam).
- T037 OFFLINE BUILD DONE 05c3ab8: analysis/ tables (Wilson, exact McNemar, seeded paired
  bootstrap, no winner claim). go vet/test all PASS; 226 core Python + 15 analysis PASS;
  hosted_runtime 43 PASS/12 SKIP (T043 Go-sample env); seed hash unchanged. UNRUN: real attempt data (T034).
- T035 OFFLINE BUILD DONE 628700a: tests/reliability 29 in-process faults (hierarchical
  index faults now run; no skips). Same full checks PASS (hosted_runtime 12 SKIP, T043 env),
  seed unchanged. UNRUN: faults against real PG/MCP/hosted services; T036 concurrency.
- T033 GENERATOR OFFLINE BUILD DONE 371857a: catalog/scaled 10/100/1000 nested seeded
  catalogs, read-only typed mocks (new mocktools unit tests), dev index, manifests;
  catalog-gen verify OK + tamper rejected. Same full checks PASS, seed unchanged. Full
  context at 100/1000 exceeds hosted input budget (outcome). UNRUN: MCP server mock
  registration, extra distractor domains, index memory measurement, pilot.
- T032-PREP OFFLINE BUILD DONE 0353daa: contracts/v3 (catalog-size-aware pins, Event v3)
  and hosted/v2 (strategy-labelled request, v1 budgets); Go embeds both; agent wires
  four pinned strategies (hierarchical routing = reserved hosted call 1, standalone).
  Independent review APPROVE (P3 only). go vet/test all PASS; 242 core+contract+analysis
  Python PASS; hosted_runtime 43 PASS/12 SKIP; seed unchanged. UNRUN: Python launcher
  emitting hosted v2, live hosted runs, scaled-catalog serving, production embedder.
- EMB PRODUCTION EMBEDDER PREPARED f9a1fb0 (download user-approved after admission):
  all-MiniLM-L6-v2 @1110a243, config bfefeccb; offline precomputed query vectors,
  production indexes for catalog/v1 + scaled 10/100/1000 (catalog-build verify OK);
  registered in contracts/retrieval/embedder/production-v1.json; agent loads it.
  Review APPROVE (P2 residual: held-out task IDs are hashed inputs, so T039 must
  rebuild indexes). go vet/test PASS; 253 Python PASS/4 SKIP (embed group; 9 PASS in
  embed venv); hosted_runtime 55 PASS/12 SKIP; seed unchanged. UNRUN: index memory
  measurement, agreement with sentence-transformers reference, held-out vectors
  (after T039), launcher hosted v2, scaled serving, all live runs.
- T046 DONE 2ac7d13: reviewed source 6d7b7a5 + independent tests integrated; actual PG
  proof (fresh admission, image af744e5, five owned mappings prepared/sealed/settled-
  compared/cleaned, peer TENANT-002) in state/reviews/T046-runtime.md. Full verify PASS,
  80 focused PASS. UNRUN: agent-level denied-call tests over these mappings (T020).
- T026–T031 DONE (reconciled; implementations already on main e8e1ab4..e4ffca2). T028
  memory measured after fresh admission: indexes rebuild byte-identical, peak load 76 MB
  (1000-tool production), limit enforced; retrieval go tests PASS. Evidence
  state/reviews/T026-T031-reconcile.md. UNRUN: live strategy runs and scaled serving (T032+).
- T020 DONE: live runtime security proof attempt 02 on images from d299cab (drafter 54
  PASS, reader 1 PASS, zero writes across five mappings, service/agent boundary), independent
  evidence review APPROVE; state/reviews/T020-runtime.md. UNRUN/P2: no monitor record for
  attempt 02 monitor gap (BUG054 now fixed on main); public-security-export.json for
  attempt 02; UNRUN: model-driven denied calls.
- T044 CODE INTEGRATED f04acbe (task stays WAITING for the live probe): host OpenRouter
  evidence collector, attestation/settlement verifiers, --hosted-live, BUG-057 CA fix;
  review APPROVE state/reviews/T044-code-review.md. Build-only PASS 2026-11-21 on
  23ff66a (`paid-live` agent `sha256:c8d9807a6f70…`); state/reviews/T044-build-20261121.md. UNRUN:
  live probe (credits $0); runbook state/reviews/T044-probe-runbook.md,
  scripts/t044-probe/run_t044_probe.py (Supervisor + monitor.json; build-only mode);
  preflight `images_head_sync` + `budget.py` effective gate (a707ea2).
- T023 RUNBOOK scripts/t023-live/run_t023_invoice.py (smoke-invoice; shared hosted_runner).
  UNRUN until T022 + credits.
- PAID PATH BLOCKED 2026-11-22: OpenRouter `effective_remaining_usd=0`; host/preflight/
  images ready; see state/PROGRESS-PAID-PATH.md. UNRUN: T044 live and downstream chain.
- SCALE CODE INTEGRATED b884e4c..10878e2: hash-pinned 100/1000 MCP mocks,
  server listing parity and agent catalog_size pins; go verify PASS. UNRUN: container
  serving, pilot.
- T032 OFFLINE GATE DONE: tests/fairness/gate_test.go + launcher.test_hosted_pinned
  fairness parity; go/python tests PASS. UNRUN: live server ACL for scaled sizes.
- T035 reconciled DONE (offline harness was 628700a; tests/reliability PASS).
- LV2 CODE INTEGRATED 5721aeb: pinned hosted retrieval (--retrieval), hosted v3
  bundle, strategy mounts merged with --hosted-live; verify PASS. UNRUN: live runs.

## Authority, scope and current evidence

The user's **MCPBench — Node 1 Project Kickoff** specification is the product
source of truth. Research question: how MCP tool retrieval affects task success,
latency, token usage, cost and reliability as catalogs scale. Compare full context,
semantic top-k, hybrid (authorization/metadata, keywords and vectors), and
hierarchical domain selection without assuming a winner. Same permissions,
fixtures, model settings and execution budgets apply to every strategy.

The earlier architecture needs reconciliation: retain the three-tool invoice
smoke slice, then establish ten executable tools before growing synthetic catalogs.
Use a Go MCP service, small Go model agent, **Python evaluation runner**, PostgreSQL,
structured JSONL logs with run IDs and deterministic artifacts, planned OpenRouter
GPT-OSS-20B (native Ollama optional and untouched),
and isolated Compose resources. OpenTelemetry and Jaeger are deferred to v2.
Python owns reset/execute/grade/artifact orchestration; the Go agent owns
model conversations and model-facing MCP schemas. The trusted launcher carries
process transport only; server/catalog/grader code may inspect schemas as needed. Evaluation credentials never reach the agent.

Read-only refresh at 14:23 America/Los_Angeles confirmed i7-7820HQ (4 cores/8
threads), Quadro M1200 PCI device, 30 GiB usable RAM/25 GiB available, 3.6 GiB swap
used, 229 GiB project disk available, load 0.39/0.49/0.46. Two one-second samples
had zero swap-in/out and 93–94% CPU idle; memory PSI averages were zero. Docker
inventory, ports and Ollama tags/loaded models remain denied by session access;
`nvidia-smi` cannot communicate with the driver, cause unverified. These are not
proof that host services are absent. Git reports no valid repository and `.git`
is read-only. Existing files are planning docs and AGENTS.md; no application,
Compose or separate tasks/ index exists. This is historical audit evidence;
state/CURRENT.md and documentation context/reservation files were created for the
approved wave. No builds or inference were run.

## Task semantics

Priority: P0 = safety, validity or prerequisite blocker; P1 = first baseline and
credible comparison; P2 = later resilience/reporting. Status: READY = dependencies
complete and current access sufficient; IMPLEMENTING/CANDIDATE = assigned or
frozen documentation work; DONE = integrated with required validation evidence; BLOCKED = named external limitation;
WAITING = prerequisites unfinished. No application implementation task is done; documentation outcomes are recorded below.
Documentation-only T003–T005 assignments are expressly permitted while Git and
host access are blocked, using exclusive writable paths and content hashes. This
exception permits no application code, dependency installation, Docker operations
or live Ollama execution. Dependencies are AND edges. Re-run time-sensitive admission immediately before
costly actions even if an earlier gate passed. Apply
[task-classifier](../agents/task-classifier.md): LIGHT maintenance needs one
implementer, a focused check and orchestrator integration; FULL tasks need a
frozen candidate and independent review/test evidence before DONE. Explicit row
acceptance gates always apply. Reviewers/testers are distinct roles and inspect
the frozen candidate while its author pauses edits. Routing changes no task IDs,
dependencies, statuses or resource/security gates.

Role codes: O orchestrator/integrator, H authorized host operator, C contracts,
E Python evaluation, D database/billing, M MCP service, A Go agent/retrieval,
I infrastructure/telemetry, R independent reviewer, V independent tester.
Each row names its implementing role; R reviews FULL candidates and V validates
them. H alone supplies inaccessible host observations; O alone owns shared manifests,
state, task statuses and merges. Roles are assignments for later dispatch, not
claims that workers are currently running.

## Nodes and explicit dependencies

| ID | Task / implementer | Depends on | Priority | Status | Objective acceptance / evidence |
| --- | --- | --- | --- | --- | --- |
| T001 | Finish read-only host audit / H | — | P0 | DONE | Authorized host evidence for Docker workloads/limits/health, published ports, networks/volumes, storage roots/free space, Ollama listener/server/tag/digest/quantization/capabilities and residency; no service changes. Authenticated host model-path/df output plus fresh inventory integrated at b845082; independent R APPROVE/V PASS in state/reviews/T001-T007-*.md. No Unix boundary bypass. |
| T002 | Enable normal Git metadata / H,O | — | P0 | DONE | Host makes project `.git` writable without bypass; `git rev-parse --show-toplevel` resolves this path and clean initial planning commit recorded; no unrelated files staged. Normal initialization and baseline commit e0ce746 succeeded; independent reviewer APPROVE and tester PASS, normal task commits integrated. No remote/push. |
| T003 | Reconcile product/architecture specification / C | — | P0 | DONE | PROJECT_CONTEXT and ARCHITECTURE specify Go agent versus Python evaluator, three-tool smoke versus ten-tool baseline, native Ollama, scope and all four unchanged strategies; record decisions and remaining measured assumptions. |
| T004 | Define evaluation contract before code / E | — | P0 | DONE | EVALUATION_PLAN defines fixture/task/trace/result schemas, reset lifecycle, database oracle, exact success/failure labels, required-tool sets, metric formulas and missing-data handling; fixed invoice oracle retained. |
| T005 | Define security/resource contract / I | — | P0 | DONE | Written principal/permission matrix, credential and network boundaries, scoped reset, timeout/retry budgets, host-network tradeoff, resource admission/stop policy and negative tests; agent has no grader/admin credentials or Docker socket. |
| T006 | Freeze cross-component contracts / C,O | T003,T004,T005 | P0 | DONE | Versioned JSON schemas in contracts/ for catalog/tools, task fixtures, agent request/result, trusted principal/run-context routing, trace and grading; three smoke tools and ten baseline tools have input/output/error/authorization definitions; ambiguity resolved and R/V sign off. |
| T007 | Runtime admission evidence / H,I | T001,T006 | P0 | DONE | IMPLEMENTATION_PLAN admission met: 60-second resource sample, >=20 GiB available RAM and >=20 GiB free on relevant filesystems, no sustained swapping/regression; unused project/subnet/ports, model residency/shared use known. Recalculate model budget if >12 GiB. Metadata capability check only; T040 verifies basic tool output early and T023 verifies the real MCP invoice later. Evidence: state/audits/2026-11-08-admission.json, candidate 8ca7669, R APPROVE/V PASS; immediate pre-call refresh still required. |
| T040 | Early Ollama capability probe / H,A,V | T007 | P1 | DONE | Exact installed Qwen/digest, one bounded native chat with harmless probe_echo, strict name/JSON args and local echo verified. Attempt01 safety-aborted and retained; user explicitly approved one gated retry. Attempt02 passed in20.174s after fresh60.034s admission, 4096/512 limits and2sec monitoring; no sustained swap or service regression. R APPROVE/V14-check PASS: state/reviews/T040-retry-*.md. Immutable artifacts/probes/t040-20261108-02/hashes.json; summary state/audits/2026-11-08-T040-retry-result.json. Native tool capability only; no billing/MCP success claim. No further inference request authorized by this one-retry approval. |
| T008 | Repository skeleton and pinned dependencies / O | T002,T006,T007,T040 | P0 | DONE | Go module, Python project/lock, chosen SDK/protocol and image digests pinned; empty package boundaries and check commands agree with contracts; dependency resolution/build is admitted by explicit T007 dependency. Candidate faaadeb2 integrated95d5a7c; R APPROVE/V PASS in state/reviews/T008-*.md:46 tests,fixture CLI,locks,compile/vet,stub exits and4 official image metadata hashes. No runtime startup/inference. |
| T009 | Versioned fixtures and expected states / E | T006 | P0 | DONE | eval/fixtures contains three-tool invoice fixture, baseline fictional customers/projects/items/timesheets and expected states; valid/invalid fixture contract checks; no runtime/model dependencies. |
| T010 | Independent grader and reset tests first / E | T008,T009 | P0 | DONE | eval/grading and eval/reset tests cover correct and deliberately wrong customer/price/status/date, extra writes, stale state and failed reset; grader consumes database snapshots, not model prose; unimplemented DB path explicitly unrun until T018. Candidate7ac9006 integrated0bc049f;R APPROVE/T010-reviewer-v2.md,V PASS/T010-tester.md. Actual DB/container runtime remains UNRUN under later gates. |
| T011 | Migrations and seed / D | T008,T009 | P0 | DONE | db/ versioned schema and repeatable seed match contracts, foreign keys, money and idempotency constraints; tests authored for seed twice, migrate existing volume and rollback; live validation at T018. Candidatee0ccb15 integratedfa76565;R APPROVE/T011-reviewer-v2.md,V PASS/T011-tester.md. Actual DB/container runtime remains UNRUN under later gates. |
| T012 | Draft billing domain / D | T010,T011 | P0 | DONE | internal/billing and repository code calculate cents, reject invalid dates/IDs/quantities and unknown fields, create atomically and enforce same-key replay/changed-payload conflict; unit tests pass, PostgreSQL cases await T018. Corrected candidate independently R APPROVE/V cached tests PASS; live Go/MCP workflow remains T019/T023. |
| T013 | Three-tool MCP adapter / M | T012 | P1 | DONE | cmd/billing-mcp + internal/mcp implement pinned 2026-07-28 discovery/negotiation and tools/list/call, three exact schemas, Host/Origin checks, server-side per-call ACLs and trusted run-context routing to the evaluator-owned isolated DB/schema, bounded results and errors; real MCP client tests passed independently on frozen aaeefdd, integrated4badae1; R APPROVE/T013-reviewer.md, V PASS/T013-tester.md. Actual DB/trace join remains T019. |
| T014 | Full-context agent loop / A | T008,T010 | P1 | DONE | cmd/agent + internal/agent, internal/ollama implement all authorized schemas, transcript/call correlation, trusted idempotency metadata, fixed endpoints, budgets and bounded retries; scripted-model tests reject invalid/unknown/unauthorized calls without executing them. Corrected candidate independently R APPROVE/V cached tests PASS; live Go/MCP workflow remains T019/T023. |
| T015 | Safe Compose/configuration / I | T008,T005 | P0 | DONE | compose.yaml and containers/ define separate project/volume/internal DB, loopback MCP candidate 18081, non-root agent with no listener, CPU/RAM limits, no privilege/socket/external volumes; render/static checks pass without startup. Candidatea5c0096 integrated039f990;R APPROVE/T015-reviewer.md,V PASS/T015-tester.md. Actual DB/container runtime remains UNRUN under later gates. |
| T016 | Python lifecycle and artifacts / E | T010 | P0 | DONE | eval/runner runs reset-check-execute-snapshot-grade-save-reset; failed reset blocks execution and records failure; per-run DB/schema isolation with scoped cleanup, persisted artifacts outside reset scope; scripted agent process contract tests pass. Corrected06ccb00 integrated9d56836;R APPROVE/V49testsPASS;realbackend/CLItransport remains T018/T019. |
| T017 | Structured JSONL instrumentation / I | T008,T006 | P1 | DONE | observability/ library/adapters define correlated JSONL events with run/call IDs for retrieval/model/MCP/DB, redaction, monotonic durations and durable local artifacts, trace-size cap; logging failure preserves summary where possible and marks artifacts incomplete; no OpenTelemetry, Jaeger or collector in v1. Candidated443fee integratedad6833f;independentR APPROVE/V PASS inT017-reviewer.md/T017-tester.md. Go full-validatorcallback required;runtimewiring/fulltrace/aggregatecaps T019/T021 UNRUN. |
| T018 | Build/start owned test stack and validate DB/oracle / O,V | T007,T010,T011,T015 | P0 | DONE | Sequential bounded build/start of owned test DB only; actual seed/migration/reset/grader adversarial tests pass against PostgreSQL; existing-service health unchanged, ports/limits checked; record results, preserve unrelated volumes. OwnedDB created healthy without host publication;9realPGtests+grant correction+productionbackend lifecycle passed, renewed independent retry3 admission and10realPGtests+productionbackend lifecycle PASS. R APPROVE/T018-backend-reviewer-v2.md,V PASS/T018-tester.md;source047c030+f2c4dc9 integrated0cfdc37+6996d07. Earlier RAM failures retained. |
| T019 | Deterministic full-stack integration / O,V | T013,T014,T016,T017,T018 | P0 | DONE | Integrate telemetry, run real MCP with scripted model and Python harness; exact 25,000-cent draft graded, wrong writes fail, reset restores seed hash, replay/concurrent duplicate create one row; timeout-after-commit retry safe. Candidate127e06a integratedecd5d89; independent scoped sourceR/V and T019-runtime-tester.md PASS. Three real CLI scenarios plus two SDK regressions, all five cleaned/revoked; root full manifest/redaction/baseline checks PASS. Native inference remains UNRUN. |
| T020 | Runtime security negative tests / V | T019,T046 | P0 | DONE | Live proof attempt 02 (d299cab images): 54+1 go tests, zero writes, service/agent boundary; review APPROVE state/reviews/T020-runtime.md. UNRUN: sanitized public denial exports, model-driven denied calls. and discovery coverage added: candidate d71e257 integrated41adcb2, independent source R APPROVE/offline V PASS in state/reviews/T020-error-repair-*.md. Live evidence remains UNRUN. Current blocker: trusted singleton fixture preparation cannot create the required valid second-tenant peer; no tenant relabeling/bypass is permitted. User approved the reviewed allowlisted fixture extension on2026-11-20; T046 must pass independent review/testing first. Independent tests/security review and actual isolated runtime proof establish no grader/admin-secret access, denied calls cause zero writes and no model-controlled network/shell tools. Existing host-network residual reach documented. Hosted boundary is separately T044. |
| T021 | Baseline observability/metrics verification / V | T019 | P0 | DONE | Reviewed metrics/Event v2 UUID source b4e6a9b integrated through825380f; independent40telemetry+3lifecycle+187corePython and all-Go checks PASS; main telemetry/security checks PASS. tests/telemetry verify known counts/durations, missing data, failed-attempt costs and duplicate rejection. Actual functional v2 trace/summary acceptance PASS on2026-11-19:40 telemetry tests, actual five UUID producers, interval arithmetic, 39 manifest refs and typed ControlChain validated. Both diagnostic attempts retained; completed retry EXCLUDED from research comparisons for the outer resource flag (BUG054). Reports state/reviews/T021-runtime-{tester,resource-review}.md. This is functional instrumentation proof, not live-model or benchmark success. Evidence: state/reviews/T021-stream-*.md. |
| T022 | Hosted live-call readiness review / O,R,V | T020,T021,T044 | P0 | DONE | Fresh host admission and DNS/TLS evidence, pinned GPT-OSS-20B provider/retention/price/config identity, verified strict ZDR settings and remaining aggregate spend; all deterministic checks/reviews pass, no open P0/P1, monitoring/abort controls ready. No local model residency prerequisite for hosted-only calls. | DONE 2026-11-23: state/reviews/T022-readiness-review.md (GO).
| T023 | One live OpenRouter draft / O,V | T022 | P1 | DONE | Pinned openai/gpt-oss-20b emits MCP tool calls and persisted invoice matches independent oracle; replay stable, actual usage/cost/routing and host measurements saved; all charges fit remaining $10 tranche. Failure is retained, never substituted with scripted success or another provider/model. | DONE 2026-11-23: state/reviews/T023-live-acceptance.md.
| T024 | Extend to ten executable tools / D,M | T023,T045 | P1 | DONE | OFFLINE BUILD DONE (2cc0d84): ten MCP tools + ACLs. WAITING: live PG read-SQL validation after T023. specified read-only tools from catalog below, project/timesheet migrations/seeds and authorization checks; all ten execute real seeded queries; three-tool invoice unchanged and every tool has success/invalid/denied tests. | DONE 2026-11-23: live ten-tool PG validation, state/reviews/T024-live-acceptance.md.
| T025 | Ten-tool full-context baseline / E,V | T024 | P1 | DONE | Versioned development tasks with required-tool sets; held-out fixtures reserved unopened until frozen comparison; three serial development-only smoke attempts including invoice/project/timesheet reads produce complete grades/traces/reset hashes; report all outcomes with fixed model/budget. | DONE 2026-11-23: state/reviews/T025-live-acceptance.md.
| T026 | Freeze retrieval comparison protocol / C,E | T025 | P0 | DONE | Freeze splits, query construction, k, metadata/ACL filters, embedding/tokenizer/model versions, fusion, hierarchy, tie rules, catalogs, budgets and pilot procedure before held-out use; attempt-count selection rule fixed now, final counts registered at T039; explicit definitions below resolved into contract fixtures. |
| T027 | Selector interface and full-context adapter / A | T026 | P1 | DONE | internal/retrieval API accepts query/history/catalog/principal/budget; returns authorized ordered tools, scores and cost trace; full-context exposes every authorized schema without truncation; common contract tests. |
| T028 | Frozen catalog/index builder / I | T026 | P1 | DONE | catalog/ snapshots/index manifests hash schemas and embedding config; invalid schema fails, stale/missing index explicit, permissions never inferred from embeddings; index build limits and memory measured after fresh T007 admission. |
| T029 | Semantic top-k / A | T027,T028 | P1 | DONE | internal/retrieval/semantic/ passes frozen ranking/tie/ACL tests; top-k schema IDs and embedding/query costs recorded; missing index fails per frozen policy; no silent full-context fallback. |
| T030 | Hybrid selector / A | T027,T028 | P1 | DONE | internal/retrieval/hybrid/ enforces authorization/metadata before frozen keyword/vector fusion; deterministic ties, known ranking fixtures, denied-tool tests and all filtering/retrieval costs recorded. |
| T031 | Hierarchical selector / A | T027,T028 | P1 | DONE | internal/retrieval/hierarchical/ selects frozen authorized domains then tools; all routing calls/tokens/latency charged inside same total budget; missing/wrong domain decisions observable; adversarial domain fixtures pass. |
| T032 | Cross-strategy fairness gate / V | T029,T030,T031 | P0 | DONE | Equal principal/model/tasks/execution limits/DB start hashes; retrieved required-tool coverage and oracle metrics validated; unauthorized execution blocked at server for every strategy; protocol and dependency manifests immutable. |
| T033 | Catalog scaling and pilot / E,I | T032 | P1 | DONE | OFFLINE: 10/100/1000 catalogs, mocks, indexes (371857a) and SCALE serving (10878e2) integrated. Still WAITING: live pilot 10/100/1000-tool catalogs; each exposed tool has a sandboxed executable implementation or explicitly typed safe mock; pilot checks context overflow, feasible run counts and host pressure without held-out tuning. | DONE 2026-11-23: pilot v2 72/72, state/reviews/T033-pilot-acceptance.md.
| T039 | Final campaign preregistration / C,E | T033 | P0 | DONE | Exclusive output `docs/benchmark/PREREGISTRATION.md`; before held-out access, publish immutable pilot-derived task/repetition counts, seeds, order, exclusions, model/catalog/index/config hashes and analysis plan; R verifies adherence to T026 selection rule; no test-set tuning. | DONE 2026-11-23: docs/benchmark/PREREGISTRATION.md published at 8b191ea (before held-out access); Addendum A index hashes 4d940bf; protocol amendment v1.1 (0c3a013); held-out corpus heldout-v1; campaign manifest t034-v1 (450 attempts, r=5).
| T034 | Controlled benchmark campaign / O,E | T039 | P1 | DONE | Frozen pilot-derived counts, four strategies, counterbalanced order, serial attempts, controlled state and fresh admission; retain all attempts including timeout/overflow; exact rerun manifest and immutable raw artifacts. |
| T035 | Reliability injection harness / I,V | T032 | P2 | DONE | tests/reliability scoped faults for index/server outage, timeouts, duplicates, schema changes and telemetry loss; deterministic expected failure/recovery labels; no host/global fault injection; shared budgets enforced. |
| T036 | Bounded concurrency/contention experiments / O,V | T034,T035 | P2 | DONE | Separate fresh capacity review defines max concurrency/workload; run isolation and same-key tests show zero cross-run contamination; pressure abort verified using owned workloads only, no interference deliberately applied to homelab apps. |
| T037 | Reproducible analysis / E | T034,T035,T036 | P1 | DONE | Export t034-v1-20261125-0426, 450 rows, 371 comparison-valid; rerun byte-identical. analysis/ recomputes success, retrieval, latency, token/compute and reliability tables from immutable attempts; paired comparisons with denominators/uncertainty, failures and context limits retained; missing energy/cost explicitly unavailable. |
| T038 | Final report and reproduction gate / C,O | T037 | P1 | DONE | reports/ documents measured tradeoffs, failures, hardware/model/catalog hashes, commands and limitations; independent V reruns analysis and one small allowed trial, R verifies claims against artifacts; no unsupported winner claim. |
| T041 | OpenRouter planning amendment / O | T003,T004,T005 | P0 | DONE | Approved GPT-OSS-20B/OpenRouter direction recorded consistently across current docs/DAG: optional untouched Ollama, strict ZDR/pinned provider, aggregate $10 cap, credential boundary, independent gates and user-owned charts. Independent R APPROVE/V PASS in state/reviews/T041-planning.md; all 12 frozen hashes reverified, 45-node DAG acyclic with complete prerequisites. Reviewed content integrated at 95ba670 with user approval; no runtime changes. |
| T042 | Freeze hosted contracts and negative cases / O,E,I | T041,T006,T019 | P0 | DONE | Versioned hosted config/request/invocation/result/trace/launch and spend contracts freeze exact provider/ZDR/key/cost/budget boundaries, with no runtime enforcement claim. Final ae5449f integratedd1b27f9, independent R APPROVE/V23adversarial+209corePython PASS, both CLIs VALID, historical10hashes unchanged; all-Go compatibility PASS on unchanged Go sources. Includes BUG042–045 repairs and usable bound ingress before any output exists. Reports state/reviews/T042-*.md; independent tests through4dcbcb7. Actual secret/storage/provider/enforcement remains T043/T044. |
| T043 | Go OpenRouter adapter and launcher wiring / A,I | T042,T014 | P1 | DONE | Implement narrow hosted adapter for openai/gpt-oss-20b, fixed TLS endpoint, private key delivery, exact provider allowlist/no fallbacks, required parameters/ZDR, validated tool dispatch, bounded retries, usage/cost/reservations and optional explicit Ollama selection. Offline fake-HTTP tests cover malformed/missing usage, routing drift, rate-limit/timeouts/unknown charge, secret redaction and cap/crash recovery. Final candidate `68c9a465` integrated `e4dbf6a`; independent R APPROVE/no open P0/P1 and V all-Go +54 hosted Python +12 final sample cases PASS; unchanged239+5 regressions PASS. Actual artifact joins and durable known/unknown accounting verified; BUG046–053 resolved in source/fixtures. Reports state/reviews/T043-{go-review,integration-tester}.md. Live provider/secret/mount proof remains T044 UNRUN; no paid calls. |
| T044 | Hosted boundary validation and harmless probe / O,R,V | T007,T020,T021,T042,T043 | P0 | DONE | Offline adversarial tests and actual revised agent UID/mount/env/secret isolation pass; effective provider-side key ceiling, strict-ZDR eligibility/settings, pinned endpoint/rates and durable remaining budget proved. BUG054 supervisor merged (6199aa2). Before any live probe, liveness/trigger/signal-provenance checks without relaxing thresholds. After fresh admission, one bounded harmless hosted tool probe validates real tool result, usage, provider/model identity and ledger reconciliation. All failures/charges retained; unavailable evidence blocks, never relaxes policy. No billing success claim. | DONE 2026-11-23: accepted run t044-probe-20261123-0223 (f083d13), state/reviews/T044-live-acceptance.md; pin amended to amazon-bedrock/eu-west-1 (operator).
| T045 | Repeated invoice baseline and graph exports / E,V | T023,T021 | P1 | DONE | Freeze serial full-context development-only attempt count/order/config and upper spend bound before execution; collect within remaining $10 tranche, no new tranche inferred. Export versioned CSV/JSON rows for all planned attempts with independent grades, routing/config IDs, timings/units, token/cost completeness, null reasons and failures. Independent tests reconcile rows/aggregates to immutable artifacts; R/V pass. User exclusively owns Altair charts/notebooks. | DONE 2026-11-23: state/reviews/T045-live-acceptance.md (export r2; BUG-061/062 fixed, BUG-063 open).
| T046 | Trusted second-tenant security fixture and harness / D,V | T019,T043 | P0 | DONE | Implement user-approved docs/T020_SECOND_TENANT_PROPOSAL.md: closed immutable baseline/peer fixture identity registry, metadata-bound controller lifecycle resolution, explicit peer preparation, and fixed read-only security harness. Preserve frozen baseline/oracle/schema/task bytes and existing opaque per-run token/ACL enforcement. Tampered or self-consistently rehashed fixture, wrong/missing/ambiguous tenant/version/migration metadata, arbitrary paths and established-peer fallback reject. Independent R APPROVE/no open P0/P1 and V baseline/peer lifecycle plus actual PG proof PASS before T020; root alone performs admitted runtime. |
| T049 | Breadth catalog v2 and retrieval protocol v2 / D,E,V | T033,T034,T048 | P0 | DONE | Context pack state/task-context/T049.md: catalog/scaled-v2 (10 % billing near-duplicates, 90 % tools across 15 new fictional domains, seed 20261125), mcpbench-retrieval-v2 (20 domains, max_domains 3), workspace:read mocks, v2 prod indexes, offline exposure tool scripts/t049-exposure; v1 unchanged and reproducible. Parameters frozen before measurement. No paid calls. | Integrated ad8cbf6 (R APPROVE after one fix pass; make check PASS). Pass 1 added the frozen v2 real-tool description overlay (aa198a92…) and full v2 launch wiring. Offline exposure (development tasks): v2 15/27 at 10, 4/27 at 100, 0/27 at 1000.
| T050 | Held-out v2 task corpus / D,V | T049 | P0 | DONE | eval/fixtures/heldout-v2 (manifest 8cbc75ce…): three new families on the unchanged fixture, hash-assigned under the unchanged split rule; oracle validates per corpus. Integrated ad8cbf6. |
| T051 | Campaign v2 (Gemma P2, catalog v2, r=3, 270 attempts) / O,D,V | T049,T050 | P0 | DONE | 270/270 run (exit 0); BUG-082…086 infrastructure; BUG-087 grader fix + offline regrade (Deviation 4): full context 27/27, ranked 42–48 %. Exports/analysis under artifacts/{exports,analysis}/t051-v2-20261204-0616*. |
| T052 | Follow-up: exposure mechanism on held-out v3 (6 tasks, 1000 tools, full/semantic k10/hierarchical k10, r=1, 18 attempts) / O,D,V | T051 | P1 | DONE | Prereg Addendum B/B2/B3. 18/18 valid, all 18 offline predictions matched: full context 6/6; semantic and hierarchical 3/6 (pass the direct one-tool tasks, fail every implied-lookup task; router chose correct domains, within-domain ranking missed the lookup tool). $0.27. |

## Shared assumptions for this wave

[WAVE1_CONTRACT_ASSUMPTIONS.md](WAVE1_CONTRACT_ASSUMPTIONS.md) is the approved
planning baseline for T003–T005. It is not a substitute for T006 machine-readable
contracts. T006 is READY after these documentation prerequisites pass, but is not DONE
until its machine-readable schemas, independent review and validation pass.
READY does not authorize dispatch; the next wave still needs user approval.

## Catalog contract to freeze at T006

Smoke tools: `billing_list_customers`, `billing_list_items`,
`billing_create_draft_invoice`. Proposed baseline adds seven read-only tools:
`billing_get_customer`, `billing_list_projects`, `billing_get_project`,
`billing_list_timesheets`, `billing_get_timesheet`, `billing_list_invoices`,
`billing_get_invoice`. No sending, payment or production API capability. T006
specifies trusted principal/run-context transport, DB/schema mapping and evaluator
control rights (never model-chosen), as well as pagination/result caps, IDs/date filters and exact error schemas before
any implementation. T024 may not invent these during coding. Permission fixture
includes billing-reader (reads only) and billing-drafter (reads + create draft);
server independently enforces every call using a trusted synthetic principal.

## Acceptance definitions shared by nodes

- Invoice smoke oracle: CUST-001, 2026-11-07 invoice, 2026-11-21 due, USD,
  SVC-CONSULT quantity 2 × 12,500 cents, total 25,000 cents, tax zero, status draft,
  one invoice and no unrelated writes; final answer identifies persisted ID.
- Controlled reset: a dedicated per-run database or schema inside MCPBench's own
  PostgreSQL, canonical seed fingerprint before execution and after cleanup;
  infrastructure credentials only in evaluator/control plane. Compare all relevant
  tables and detect unexpected records. Save evidence before cleanup even on failure.
- Metrics: recall = required authorized tool IDs exposed / required IDs; precision
  = relevant authorized IDs exposed / exposed IDs, with null for zero denominator;
  required sets fixed per task and retrieval step at T004/T026. Unsupported
  alternative valid plans need fixture annotation before held-out scoring.
  Report denied selection attempts separately from executed unauthorized calls
  (the latter must be zero). Attribute errors by observable stage, allow multiple
  labels, and mark reasoning attribution uncertain when evidence cannot separate it.
- Cost: observed CPU/container memory, model durations and tokens per successful
  task; total attempt compute divided by successes, null if zero. Local inference
  dollar/energy estimates require declared measurements/rates; never invent prices.
- Comparable budgets include routing, retrieval, embeddings, model turns, retries
  and tools. Separate one-time index build from per-task cost, never hide it.
  Overflow/timeouts are outcomes, not grounds for silent catalog truncation.
- No task completion by narrative: R reports no open P0/P1, V supplies observed
  PASS/FAIL/UNRUN evidence for every criterion, O records handoff and state update.
  Checks requiring T007 remain UNRUN until admitted. Read-only planning review
  does not imply code or live-model validation.

## Accepted documentation wave — 2026-11-07

T003/T004/T005 are DONE under the explicit documentation-only exception: source
candidates frozen at state/candidates/wave1-frozen-v2.json, independent reviewer
APPROVE and tester PASS at state/reviews/wave1-reviewer-v2.md and
state/reviews/wave1-tester-v2.md. Cross-document late-write lifecycle finding was
fixed before acceptance. No Git commit/merge or runtime verification is claimed.
T006 is READY but unstarted/unapproved; T001/T002 remain BLOCKED. All other nodes
remain WAITING; no runtime or application implementation is approved.

## Permission refresh wave — 2026-11-07

Current facts: see NODE1_AUDIT.md. T002 is DONE with normal Git baseline
e0ce746 and independent review/test; T001 remains BLOCKED on actual model-storage filesystem verification,
not Docker/Ollama sockets. Reopen T003–T005 only for bounded documentation refresh
against these observations; their earlier v2 approval remains historical evidence.
Use separate Git worktrees and exclusive files. T006 waits for refreshed candidates;
no application, Docker mutation or live Ollama call is authorized. Metadata tool
capabilities do not complete T040. Python evaluator, Go server/agent, four strategies
and JSONL-only v1 remain unchanged. OpenTelemetry and Jaeger remain v2.

## Permission-refresh acceptance

T002 and refreshed T003–T005 are DONE: independent access-refresh reviewer APPROVE
and tester PASS in state/reviews/access-refresh-reviewer.md and
state/reviews/access-refresh-tester.md. Three clean exclusive task commits were
cherry-picked into main; reviewed source hashes match. No P0/P1 documentation
finding remains. T001 is still BLOCKED solely on service-account model-storage
target/filesystem verification. T006 is READY for the next contract wave, not DONE.
T007, T040, T008 and all application/runtime tasks remain WAITING.

## Active v1 goal authorization — 2026-11-07

The user explicitly authorized autonomous execution of eligible DAG tasks with
independent review/testing and integration. Routine transitions, including T040
after T007, no longer need repeated per-wave approval. Existing resource/security
gates remain binding; security-sensitive changes, architecture changes, unresolved
P0/P1 and genuine blockers require stopping rather than bypass. OpenTelemetry,
Jaeger and dashboard are outside v1. T006 is now IMPLEMENTING in an isolated
worktree; T001 revalidation still fails service-account model-path reads/sudo.
No runtime gate is waived and no loaded-model inference is performed.

## Contract milestone accepted

T006 DONE at reviewed candidate32bafe0, integrated normally; reviewer APPROVE and
tester PASS in state/reviews/T006-reviewer-v3.md and T006-tester-v3.md. Main-checkout
32 contract tests and Catalog/Task CLI validation PASS; source hashes match. T009
is now READY independently of runtime access. T007/T040/T008 still wait on T001
actual model-store evidence plus their other prerequisites. Runtime proofs UNRUN.

## Fixture milestone accepted and admission impasse

T009 DONE at reviewed f6b196e, merged normally. Reviewer APPROVE/tester PASS in
state/reviews/T009-reviewer-v1.md and T009-tester-v1.md; 46 combined tests and
corpus CLI PASS in main. All11 source hashes match approved candidate. No static
P0/P1 remains. Recalculated DAG has no READY tasks: T001 model-store filesystem
evidence remains BLOCKED, T007/T040/T008 and all downstream work are WAITING.
Fresh20:00 host checks still have working Git/Docker/Ollama and sudo authentication
required for private model-path readlink/df. No security/resource gate is waived.
