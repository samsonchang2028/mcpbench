# MCPBench v1 contracts

T006 candidate: a contract bundle and offline validator, not an MCP server,
database, agent or observed benchmark. No grant, runtime operation or live model
call has been performed by this task. The approved behavior lives in
[architecture](../docs/ARCHITECTURE.md), [evaluation](../docs/EVALUATION_PLAN.md),
and [security/resource rules](../docs/SECURITY_RESOURCE_CONTRACT.md).

## Files and validation

- [Manifest](manifest.json) pins the schema and catalog bytes with SHA-256.
- [Schema](v1/schema.json) uses Draft 2020-12 and named definitions for data,
  tools, fixtures, requests/results, JSONL events, grading and private control data.
- [Catalog](v1/catalog.json) fixes all ten tools and their input/output references;
  its first three tools form the invoice smoke slice.
- [Examples and negative cases](v1/cases.json) are synthetic contract tests, not
  results. Separate example files show the same major wire objects. They contain
  no usable capability or DB secret. Full task/seed fixture sets remain T009 work.
- [Protocol](PROTOCOL.md) freezes launch transport, privileges, settlement, hashes,
  pagination, retries and error handling that schemas alone cannot establish.

Run from the repository/worktree root with the already installed dependencies:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest contracts.tests.test_contracts -v
PYTHONDONTWRITEBYTECODE=1 python3 -m contracts.validate Catalog contracts/v1/catalog.json
PYTHONDONTWRITEBYTECODE=1 python3 -m contracts.validate Task contracts/v1/task.example.json
PYTHONDONTWRITEBYTECODE=1 python3 -m contracts.validate ControlChain contracts/v1/control-chain.example.json
PYTHONDONTWRITEBYTECODE=1 python3 -m contracts.validate ControlChain contracts/v1/read-control-chain.example.json
PYTHONDONTWRITEBYTECODE=1 python3 -m contracts.validate ControlChain contracts/v1/failed-control-chain.example.json
PYTHONDONTWRITEBYTECODE=1 python3 -m contracts.validate EventStream contracts/v1/interrupted-trace.example.json
```

[requirements.txt](requirements.txt) records the exact installed validator dependency
versions used for T006; this task installs nothing. Python 3.14.4 was used. T008
will integrate these requirements with the application's pinned environment.

Use `load_bytes`/`load_file` and `validate`, not a shape-only JSON Schema call.
The loader rejects duplicate keys, non-finite values, invalid UTF-8, excessive
nesting and documents over 1 MiB. Integers are strict lexical JSON integers:
`2` is accepted; `2.0`, exponent forms for integer fields, booleans and strings are
not normalized into an integer. Dates and UTC timestamps are explicitly asserted,
including rejecting 24:00, impossible dates, timezone offsets and leap seconds.
All schema references resolve inside the bundle; network retrieval is disabled.

`validate_task_fixture` checks the task/fixture identity and canonical expected
prices against the independently seeded items. `seed_hash`, `payload_hash` and
`schema_name` implement the frozen canonical/identifier rules. Validation failures
raise `ContractError` with a bounded category, without echoing argument values.

The manifest registers every standalone example and its named contract; the tests
validate the entire registry. `ControlChain` cross-validates phase messages, host
exit/delivery records, verifier scope and one shared post-agent budget. `Event`
requires evidence specific to its operation; `EventStream` checks a complete trace's
sequence, identities and operation closure. Its example is a JSON array for offline
validation; production transport remains one individually bounded Event per JSONL
line. A single Event does not prove stream completeness.
Complete agent delivery includes its parsed AgentResult in ControlChain; host exit,
result status and observed duration must support any original PASS. Reference
equality checks compare supplied metadata; real file-byte/hash verification remains
a separate launcher obligation. Known task overruns cannot claim a passing budget.
Actual unauthorized execution invalidates comparison and requires a typed safety
incident/quarantine with no reset, independently of ordinary failed-task eligibility.

Use `validate_run_bundle(task, fixture, mapping, evaluation, agent_result)` to bind
the private workflow kind and hashes to the actual task and agent answer. Read-only
expected records name their table and must exist in the seed; successful answers
contain the exact expected ID set. Grader data stays outside AgentRequest. Successful
read-only evaluation uses the acknowledged initial fence and unchanged final state,
with no verifier capability or calls. The draft-invoice gate still requires both
verifier checks and both fences. Settled, fully observed agent failures remain
eligible measured comparisons; unsafe settlement/evidence/verification cannot.

## Contract boundary

Every top-level wire object has `schema_version: 1`. Nested SQL/domain rows use
their containing object's version and the migration version. Unknown fields,
versions and unregistered tools fail closed. The bundle currently registers the
ten baseline tools; later T026/T028 catalog extensions must register their safe
executable schemas and freeze a new schema/catalog hash before any larger catalog
is exposed. No tool is accepted merely because a retrieval index returns its name.

Schema-valid data does not prove authentication, safe mounts, database locking,
resource admission, original state correctness or observed model support. Those
require T018–T023/T040 evidence. The example `FenceReceipt` is deliberately not an
observed transaction receipt. No schema test can authorize reset of uncertain live
state, create a missing invoice through replay, or turn metadata into live success.

All four strategy IDs are reserved: `full_context`, `semantic_top_k`, `hybrid`,
`hierarchical`. This freeze implements no selector. Ranking, embedding, k, fusion,
hierarchy and held-out campaign settings remain T026/T039 decisions. V1 uses JSONL
and durable artifacts only; OpenTelemetry, Jaeger and dashboard are outside v1.

T019 causal-order repair: VerificationRequest is generated inside settle-grade,
so ControlChain validates its budget between that phase's request and result,
before the later host exit and verifier result. The example and embedded cases
now use25ms inside the existing20–30ms interval. Real increasing observations,
regressions on either side of that interval and restarted anchors/deadlines have
regression coverage. Schemas, allowed budgets, business/oracle fixtures and
reference-byte requirements are unchanged.

## Event v2 invocation identity

New telemetry uses [Event v2](v2/event.schema.json), independently registered and
hashed in `manifest.json`. The v1 schema, examples and hash remain historical.
Supporting definitions copied into v2 retain their v1 shapes; v2 registers only
Event/EventStream, not a new billing or control protocol. Python `validate('Event',
row)` dispatches on `schema_version`; the Go agent/MCP validators embed the same
v2 bytes separately. Unknown versions fail closed. `EventStream` may contain
multiple invocations; each record is checked against its declared version.

A new writer/invocation assigns a fresh UUIDv4 `stream_id`. Event identity is
`(stream_id, sequence)`; `event_id` is a local display label and must also be
unique within its stream. Run, attempt and source stay fixed within a stream.
Calls and monotonic elapsed time are local to that UUID, including across copied
files. A restarted process starts a new UUID, sequence and clock. The continuously
running MCP writer retains its UUID and clock through execution and verification.
V2 host interruption markers require `operation_stream_id` as well as operation
source/kind/call ID; they close only the specified invocation's open operation.
Historical v1 records remain valid without UUIDs and are never rewritten.

Aggregation validates all named inputs before counting, rejects any UUID appearing
under two input names (including partial copies), and rejects reused/conflicting
event IDs or sequences. Independently named legacy inputs with identical JSON
content are rejected as copies; v1 cannot prove identity for arbitrary altered or
partial copies. No UUIDs are manufactured while reading historical records.

## Hosted protocol v1

[Hosted protocol](HOSTED_PROTOCOL.md) freezes the separate hosted config,
admission/invocation/launch/request/call/result/usage/trace and aggregate-ledger contracts.
Its closed [schema](hosted/v1/schema.json) and fictional examples are registered
under `manifest.hosted_v1`. Historical v1 and Event v2 remain unchanged. Use
`validate('HostedBundle', value)` or `validate_hosted_bundle(value)` to check
cross-object bindings, freshness, prefunding, crash holds and settlement;
standalone shape checks alone do not establish those invariants. The mounted
request.json is a HostedInvocation carrying the actual config/admission/request
and single reserved grant receipt; `validate_hosted_invocation(value)` validates
that pre-run envelope before any call/result/final-ledger artifacts exist. It
reveals no aggregate ledger history and adds no mount.

The focused checks are `python -m unittest contracts.tests.test_hosted_contracts`
and the HostedBundle CLI example documented in the hosted protocol. Actual
adapter, secret mounting, durable host ledger and provider/key/privacy/spend proof
remain T043/T044 work; offline schema validity is not live readiness evidence.

## Retrieval protocol v1

T026 freezes the four-strategy comparison in
[retrieval/v1/protocol.json](retrieval/v1/protocol.json) (closed
[schema](retrieval/v1/schema.json), registered with hashes under
`manifest.retrieval_v1`), explained in
[RETRIEVAL_PROTOCOL.md](../docs/benchmark/RETRIEVAL_PROTOCOL.md). It was frozen before
any live strategy data. `retrieval_validate.validate('RetrievalProtocol' | 'SelectionTrace'
| 'EmbedderIdentity', value)` adds cross-checks (k/pilot, equal fusion weights,
catalog domains, development embedder hash, trace authorization/tie order).
Historical v1/v2/hosted contracts are unchanged. The production embedder remains
an unresolved pinned parameter until before T033. Focused check:
`python -m unittest contracts.tests.test_retrieval_contracts`.

## Contract batch v3 and hosted protocol v2 (T032-prep)

[contracts/v3](v3/schema.json) adds AgentRequest v3 (a required retrieval pin),
Event v3 (identical to Event v2 except `schema_version` 3 and the
`retrieval.completed` payload) and StrategyBudgets, registered under
`manifest.v3`. `validate.validate` dispatches on `schema_version` 3 and
[v3_validate.py](v3_validate.py) adds the cross-field rules: strategy equals
exposure, pins, catalog size bounds up to 1000, tie order, the development
embedder never reported as a semantic finding, and the native full-context
exclusion. [contracts/hosted/v2](hosted/v2/schema.json) adds HostedRequestV2 and
HostedInvocationV2 under `manifest.hosted_v2`. Their budgets are copied verbatim
from hosted/v1, which stays byte-identical, and `ENTRYPOINTS` stays v1-only.

Go embeds both schemas byte-identically (`internal/agent/schema-v3.json` and
`internal/hosted/schema-v2.json`), with embed tests guarding drift. The Go
`StrictJSON` decimal allowlist now also admits the v3 score keys. Focused checks:
`python -m unittest contracts.tests.test_v3_contracts contracts.tests.test_hosted_v2_contracts`.
The Python launcher does not yet emit v2 invocations, so offline validity is not
evidence of a live run.

The production embedder pin is registered as
[retrieval/embedder/production-v1.json](retrieval/embedder/production-v1.json)
(`manifest.retrieval_embedder_production`) without editing retrieval/v1. It is
byte-identical to `internal/retrieval/embed/production.json`, and its config
hash is recomputed by the v3 contract tests.
