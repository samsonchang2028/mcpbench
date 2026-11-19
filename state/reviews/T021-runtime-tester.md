# T021 actual Event v2 runtime acceptance — independent tester

Status: **PASS for functional T021 actual Event v2 trace/metrics acceptance
(2026-11-19); EXCLUDED from research comparisons because the outer resource
monitor retained a late flag.** This is not an unqualified successful benchmark
run. Fresh retry runtime trace and metrics checks PASS below. The earlier abort
remains separate retained evidence.

## Fresh retry: independent public artifact checks PASS

Run `run-40340ecae9436b4c88da1254`, attempt
`attempt-b1ca3f54e92f8f5053ce2a3d`, same recorded component image digests as below.
Root released `retry-public-evidence-allowlist.json` (35 explicit files) and
`retry-derived-snapshot-proof.json` / `retry-derived-verifier-proof.json` under
`artifacts/admission/t021-20261119/`, then granted cached pure-Python checking.

The tester independently verified every allowlisted file's SHA-256 and byte size
(35/35 PASS), validated EvaluationResult and complete agent/MCP/verifier Event
streams with the authoritative validators, and confirmed final MCP retains the
exact original MCP prefix. Raw event content, sequence and clocks were preserved.
Agent 16 events, original MCP 18, final MCP 30, verifier 4. All runtime records
checked use Event v2. Agent/MCP/verifier and two evaluator invocations have five
distinct UUIDv4 producer identities. Copied actual agent input is rejected by
aggregation; concatenated duplicate events are rejected by stream validation.

An initial auxiliary check incorrectly validated each evaluator event fragment
as an independent stream; the second fragment correctly failed with a sequence
gap. Readonly inspection established files 1/2 belong to one UUID and 3/4 to a
second UUID. Assembling the four immutable fragments in their recorded order
passes authoritative validation. This was a tester probe correction, not a
production fix or relaxed assertion.

Actual trace reaggregation exactly matches persisted Metrics and metrics-details.
Independent endpoint-sweep interval arithmetic also matches all eight measured
phase/layer duration totals (absolute tolerance 1e-9 ms), preserving producer-local
clocks and avoiding nested-span addition into task latency.

| Criterion | Actual retry result |
| --- | --- |
| Agent counts | PASS: four model calls, three tool calls, zero retries |
| Verification counts and separation | PASS: two tool calls, zero model calls/retries; original assertions remain separate |
| Token availability | PASS: prompt/output totals null, eight missing components, known subtotals zero; scripted usage is unavailable, not measured zero |
| Full-context selection | PASS: exposed/authorized IDs are the three billing tools; recall 1, precision 1 against smoke required/relevant IDs |
| Original correctness | PASS reported independently by evaluator: DB, answer, budget, settlement and original assertions true |
| Verifier and final state | PASS reported: both verifier checks, verifier settlement and unchanged-state true; expected conflict failures remain in trace details |
| Oracle snapshot linkage | PASS via trusted derived proof: both validated snapshots contain one 25,000-cent invoice, one line and one linked ledger record; manifest hashes match proof inputs |
| Reset/cleanup | PASS recorded: both true with seed hash `8303fb14daf4ae93b75a9df9b2faa56ff9f28ab2d0c489689e9159ad848f9c78` |
| Financial/energy/CPU availability | PASS: cost, energy, CPU and their absent bases remain null, with explicit reasons |
| Evaluator task/post-agent scope | PASS: task 1903 ms, evaluator post-agent 5292 ms; evaluator lifecycle null with host-summary reason |
| Host measured scope | PASS: lifecycle 10326.263907365501 ms; post-agent 6563.12804017216 ms; shutdown 401.48479398339987 ms; prepare 1749 ms; excludes summary/completion publication explicitly |
| Host campaign reconciliation | PASS: recomputed one-attempt campaign matches host summary; unavailable cost/CPU/energy per-success remain null |
| Public manifest integrity | PASS: 17 of 39 evaluator manifest referents directly checked; other private referents deliberately not opened |
| Private verifier proof linkage | PASS: manifest digest equals typed derived proof; completed, two checks, zero retries, correct private key/invoice linkage reported |
| Sustained resource/comparison admission | EXCLUDED from research comparisons: retained late outer-monitor flag; exact signal timing unproved |
| Full private manifest and ControlChain integrity | PASS via released trusted-tool proof: all 39 exact hashes/bytes/modes/owners and valid ControlChain, five child exits |

Focused cached telemetry suite command:

```sh
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -W error::ResourceWarning -m unittest discover -s tests/telemetry -p 'test_*.py' -q
```

Actual result: **40 tests PASS, 4.126 seconds, exit 0**. No tests added/changed.
Readonly artifact assertions ran using the same pinned Python with
`PYTHONDONTWRITEBYTECODE=1 .../.venv/bin/python - <<'PY'` in two successful probes
and the corrected evaluator-fragment probe described above. Probe bodies used
only `json`, `hashlib`, `uuid`, `math`, `pathlib`, frozen contract validators and
the metrics module: hash/size checks, prefix equality, UUID checks, exact metrics/
details/campaign equality, duplicate rejection, public manifest reference checks,
derived private digest linkage and an independent interval endpoint sweep. No
application processes, SQL, network, Docker or inference were launched.

Released trusted proof `retry-root-integrity-proof.json` records final manifest
SHA-256 `8755d9d9b89d93fd489b722c5288e4a6ade9724673d567925f375c81a19cb645`,
matching the independently checked public manifest. All 39 referents were
verified inside trusted tooling without displaying private values; the proof
records matching hashes, sizes, mode/owner checks and valid ControlChain hash
`90a8588c63ca601085af48e7fac6d603dd90439b2d05d0d8b9576f5ded30d60a`
with five child exits. This tester read only that public derived proof and did
not independently open the private referents or ControlChain.

The immutable evaluator reports `overall_status=passed`, `task_success=true`,
`comparison_valid=true`, `artifact_complete=true`, no evaluation failures and no
quarantine. These describe its completed lifecycle. Independent resource review
accepts this evidence for functional trace acceptance while requiring exclusion
from research comparisons: CLI exit 0 and completion/cleanup were captured, but
the outer resource flag is retained and exact signal timing is not proved. The
external assessment does not rewrite immutable evaluation flags. No baseline
performance/comparison claim follows from this retry.
Native/hosted model support and actual model usage/cost/energy remain UNRUN.

## Earlier aborted attempt (retained, not reused)

One admitted actual
PostgreSQL/MCP/scripted-agent lifecycle was aborted by the sustained-resource
monitor. It does not establish end-to-end T021 acceptance. No native or hosted
inference, model-support, price, cost or energy claim follows.

## Candidate and scope

The released prestart admission records source
`0817be89eb267dd70d60ce5cb1751507a09184c7`, with MCP image
`sha256:c36b0cfc9aed54ff62d0059d9fdc7bb33d62606139a9a607c2c9c1328180d88c`,
scripted image
`sha256:73bfe2ae9a9592d44696bc87568c043c8b4d56596648dcef30fb55775b194efd`
and evaluator image
`sha256:ad01cbb52c932fae25dfdad0905533a5713360b9f5c4a6aea4e0f5706597a1a8`.
The tester inspected only static assigned source and explicitly released public
evidence. Root alone performed runtime, Docker, SQL, fencing and private
redaction checks. At the earlier abort review, no automated tests or artifact
validation had run; the later retry lease and results are documented above.
No production/test files changed.

## Aborted attempt: observed evidence

Run `run-ed82a5f5fbd59976ff71e3c6`, attempt
`attempt-638f3208fc65c68f2f39f9c1`.

- Prestart admission: PASS reported; 31 samples spanning approximately 60 seconds
  have unchanged `pswpin=773455`/`pswpout=2583915`, and all recorded admission
  checks are true.
- Sustained runtime resource gate: ABORT after `6.164418755099177` seconds,
  launcher exit `-15`. Four samples show `pswpin` values 773455, 773685, 773689,
  773690: three successive intervals with swap activity. Swapout is unchanged.
  `baseline_preserved=true`; native and hosted inference flags are false.
- Original evidence reports `original_pass`, DB, answer, budget and trace true,
  with no failures. AgentResult reports completed, four model calls, three tool
  calls and zero retries. These records are retained original evidence, not a
  completed final lifecycle or independent raw-snapshot oracle audit.
- Sampled first agent/MCP events are Event v2 with distinct UUIDv4 stream IDs
  `adc8c182-cffa-471f-8fc0-56b620aacbce` and
  `9adc4ac4-3dce-42de-8319-4215371995a7`. The first completed scripted model call
  has null prompt/output tokens and `counts_unavailable_reason=unsupported`.
  Full correlation/count validation remains unrun.
- Released allowlist records an empty verifier event file. No completed verifier
  trace, replay, metrics summary, final manifest or reset is established here.
- Root's scoped stop receipts identify only the fresh gateway/MCP as stopped and
  preserved. Its subsequently released trusted-controller fence records transition
  `verifying` to `final_sealed`, revoked authority, acknowledged verifier fence,
  zero remaining inflight, generation 2, and `reset_performed=false`.
- Public evidence allowlist references a six-secret literal scan and hashes for
  16 selected files. Its hashes are not independently checked yet. The privileged
  agent snapshot was explicitly excluded and has not been read. Sanitized verifier
  log proof reports zero credential matches and the empty-file SHA-256.

## Acceptance matrix

| Criterion | Current result |
| --- | --- |
| Prestart resource/connectivity admission | PASS reported; public samples inspected |
| Sustained resource admission | BLOCKED: observed swap activity caused abort |
| Complete Event v2 UUID correlation and duplicate-count rejection | BLOCKED: only initial records inspected |
| Original versus verifier separation | Original evidence retained; complete verifier acceptance BLOCKED |
| Scripted unavailable usage remains null | Initial model record PASS; final aggregate BLOCKED |
| Source-local latency attribution and parent lifecycle scope | Static implementation inspected; runtime summary BLOCKED |
| Actual 25,000-cent DB oracle and unchanged verifier state | Original DB PASS reported; privileged oracle audit/final comparison BLOCKED |
| Reset fingerprint and cleanup | BLOCKED; aborted attempt deliberately not reset |
| Trace/metrics summaries and final manifest hashes | BLOCKED: complete final evidence unavailable |
| Native/hosted model support, measured cost/energy | UNRUN and outside this scripted acceptance |

## Exact commands and limitations

Evidence reads used `cat` on these explicit admission-directory paths:
`prestart-admission.json`, `run-result.json`, `abort-new-containers.json`,
`abort-owned-services-stopped.json`, `fence-result.json`,
`public-evidence-allowlist.json`, and `verifier-log-proof.json`, all beneath
`artifacts/admission/t021-20261119/`.

For the aborted run directory
`artifacts/t021-v2-runs-20261119/run-ed82a5f5fbd59976ff71e3c6/`, commands read
`cat agent-output/transport/result.json evaluator/evidence/original.json`,
`sed -n '1,3p' evaluator/events/agent.jsonl`, and
`sed -n '1,2p' evaluator/events/mcp.jsonl` (actual commands used full paths).
An initial `cat` of the ambiguous supplied path
`artifacts/admission/t021-20261119/publicadmission/run-result.json` returned
No such file; root subsequently corrected the explicit allowlist path. No
directory discovery or fallback private reads were performed.

No observed production defect is established by the resource abort. Required
actual runtime criteria remain unresolved; a new attempt requires fresh admission
and cannot reuse this fenced attempt as a passing trial.
