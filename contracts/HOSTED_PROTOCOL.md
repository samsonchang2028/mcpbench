# Hosted protocol v1 (T042)

T042 accepted the final offline contracts at source `ae5449f`, integrated at
`d1b27f9` after correcting the pre-call invocation boundary. They are not an implemented T043 adapter or a live provider/key/privacy/
spend attestation. See [acceptance evidence](../state/handoffs/T042.md). All example identities, evidence
hashes, endpoints beneath the provider slug, and prices are fictional. Historical
v1 and Event v2 retain their exact bytes and meaning. Business rows, invoice
arithmetic, oracle, auth capabilities, and the model-free verifier are unchanged.

## Entry points and trust

`hosted/v1/schema.json` is a separate closed Draft 2020-12 schema. Every hosted
object has `schema_version: 1`; the name and schema ID distinguish it from legacy
v1. `HostedConfig`, `HostedAdmission`, `HostedLaunch`, `HostedRequest`,
`HostedCall`, `HostedUsage`, `HostedResult`, `HostedTrace`, `HostedLedger`,
`HostedInvocation` and `HostedBundle` are registered in `manifest.json` under
`hosted_v1`. Its example registry is separate so historical registry consumers retain their meaning.

Use the bounded loader and `contracts.validate.validate(name, value)`;
`validate_hosted_bundle(bundle)` and `validate_hosted_invocation(invocation)`
are exported by both `contracts.validate` and
`contracts.hosted_validate`. Shape validation alone is insufficient. Standalone
checks cover local invariants; HostedInvocation checks pre-run correlations and
receipt ages. HostedBundle adds full-ledger reservation/inclusion, execution
sequences and settlement transition checks across objects.
Errors contain bounded categories and never echo field values. Existing loading
rules reject duplicate keys, invalid UTF-8, nonfinite numbers, excess nesting,
over-1MiB documents and noninteger numeric lexemes in integer fields. Resolution
uses only locally registered schemas; validation performs no network, clock,
credential, mount, SQL, runtime or storage operations.

HostedRequest is the public request component: task ID, fictional prompt,
strategy, catalog ID/hash, principal and finite budgets, plus config/admission
hashes and grant ID. It excludes the legacy local-model object entirely; it
neither inserts a fabricated weight digest nor sends evaluator data to the model.
HostedInvocation delivers that request together with its immutable HostedConfig,
HostedAdmission and reserved grant receipt through the existing request mount;
AuthInput stays private and separate. No expected-state, private oracle, held-out
answers or API key field is admitted. HostedResult wraps the existing model-independent AgentResult and
adds hosted usage, trace completeness and hosted telemetry eligibility (the
`comparison_valid` field). T043 must join that field as a necessary conjunct of
the evaluator's final comparison validity; it cannot assert database correctness
or override an independently observed business outcome. An ordinary fully
observed failed-agent run can remain an eligible measured failure. Missing hosted
evidence makes eligibility false while preserving the authoritative business
outcome. AgentResult.completed is not invoice/task success. Task success still
requires the existing independent database/answer/verification lifecycle.

## Pre-execution invocation and mounted bytes

For hosted execution, `/run/mcpbench/request.json` contains a closed
`HostedInvocation`, not a bare HostedRequest. It has schema_version1,
kind=`mcpbench.hosted-invocation`, request, config, admission, reserved_grant and
reserved_ledger_hash. The agent therefore receives the actual pinned provider,
rates, settings, evidence metadata and prefunded amount before its first call.
It receives only its own fresh reserved grant, never aggregate past ledger rows,
other attempts, oracle data or credential values. The key remains solely at its
existing fixed secret path; no fifth mount, environment setting, argv flag, network
service or lookup-by-hash is introduced.

`validate_hosted_invocation(value)` is exported by contracts.validate and
contracts.hosted_validate; `validate('HostedInvocation', value)` is equivalent.
It works before calls, trace, result and final ledger artifacts exist. It checks
closed shapes, finite config/request budget agreement, policy, admission-relative
TTL metadata, config/admission/evidence hash agreement, run/attempt/grant identity,
zero consumed/full outstanding reserved state, and complete-attempt prefunding.
The reserved-ledger hash must differ from the pre-reservation ledger hash. A
standalone receipt cannot prove full-ledger inclusion, durability, aggregate
capacity, external evidence authenticity or receipt non-replay: the trusted host
must validate those against its own durable state before handing off the receipt.
HostedBundle additionally checks that the exact receipt is the grant in its
reserved ledger and that reserved_ledger_hash hashes that full reserved snapshot.

The host writes **canonical_bytes(invocation)** with no trailing newline to the
existing read-only request mount after the reservation is durably committed.
HostedLaunch.invocation_hash is SHA256 of those exact bytes; the request mount's
size_bytes must match their length. Pretty-printed example files are offline
representations and must be canonicalized before mounting. HostedBundle binds
all duplicated request/config/admission components to this actual invocation;
launch may not substitute a different envelope with otherwise matching IDs.
The host checks actual request file bytes/ownership/mount containment and receipt
freshness against its trusted current clock immediately before launch. The agent
must validate the envelope and admission freshness before dispatch, while host
admission remains the authority for private settings and aggregate spend.

T043 must implement strict dispatch for the unchanged `agent run --request ...`
argv: bounded duplicate-rejecting JSON parsing happens first. If `kind` is present,
only the exact hosted discriminator/schema version is accepted and only the
HostedInvocation validator runs. Unknown kind, wrong version, missing component,
hash mismatch or any hosted validation failure is terminal, before API-key access
or provider dispatch. There is no catch-and-retry-as-local path. If kind is absent,
only the existing exact legacy AgentRequest schema/validator may select the local
path; a malformed hosted envelope or bare HostedRequest fails that closed legacy
schema too. No environment/default backend may override this dispatch. The
separate verifier command continues accepting only its existing model-free
VerificationRequest; it never accepts HostedInvocation or opens the API key.
These are normative T043 requirements; no CLI implementation is claimed by T042.

## Route, settings and admission

Only explicit `openrouter` at exactly
`https://openrouter.ai/api/v1/chat/completions` and one of the two inference
profiles below (`openai/gpt-oss-20b` or, since the P2 amendment,
`google/gemma-4-31b-it`) is allowed.
T043 maps the exact `provider_slug` to the upstream provider allowlist, uses
allow_fallbacks=false, require_parameters=true, zdr=true, data_collection=deny,
and rejects redirects, proxies, BYOK, optional logging and native tools/plugins.
A display name is descriptive; it is never evidence for an endpoint slug. There
is no automatic Ollama/model/provider fallback. The fictional example slug
cannot authorize a real route. T044 must choose and prove an exact eligible slug.

Hosted settings are context 8192 total tokens, completion 1024 including
reasoning, reasoning effort low and temperature 0, with 8 model requests including
retries, 12 tools, at most 1 transient retry, 120000ms model request and 300000ms
task ceilings. No seed, keep_alive or think field is supported. Unsupported
settings block compatibility; T043 must not silently omit them. Each call proves
an input upper bound at most 7168 tokens using a pinned tokenizer/framing proof or
a conservative byte bound; the evidence hash binds that proof to its payload.
No schema can verify the actual prompt bytes or tokenizer implementation.
These are the P1 settings; P2 below changes only the model, provider, context,
completion and input-bound rows.

### Inference profiles (P1, P2)

Exactly two profiles are allowed. Every field of a config, its request budgets
and each call row must come from one profile; any mix is rejected (schema
`anyOf` branches in hosted/v1 HostedConfig, HostedRequest.budgets and
HostedCall, hosted/v2 HostedRequestV2.budgets and the hosted-runtime budgets;
semantic table `contracts/hosted_validate.py` `PROFILES`; Go
`internal/hosted.Profiles`; host plan table `launcher/hosted_evidence.py`).

| Field | P1 (unchanged) | P2 (probe) |
|---|---|---|
| model_id | `openai/gpt-oss-20b` | `google/gemma-4-31b-it` |
| provider_slug | `amazon-bedrock/eu-west-1` (host plan pin; schema: any slug except P2's) | `deepinfra/fp8` (schema and host plan) |
| context_tokens / completion_tokens | 8192 / 1024 | 262144 / 4096 |
| provider_context / completion ceilings | >= 8192 / >= 1024 | >= 262144 / >= 4096 |
| reasoning effort, temperature | low, 0 | low, 0 |
| input_bound_method | `conservative_byte_bound` (or `tokenizer_proof`) | `provider_context_limit` |
| input_tokens_upper_bound | len(request)+512, at most 7168 | exactly 262144 - 4096 = 258048 |
| agent preflight (context_overflow, not dispatched) | len(request)+512 > 7168 | len(request) > 1,000,000 bytes |
| extra request field | none (P1 bytes unchanged) | `"transforms": []` (no OpenRouter middle-out trimming) |
| model_timeout_ms (per call; HTTP client deadline) | 120000 | 300000 |
| task_timeout_ms | 300000 | 300000 (see below) |
| private reasoning cap carried to later turns | 16384 bytes | 16 x completion = 65536 bytes |
| provider HTTP 400 naming the context length | not applicable (pre-dispatch bound) | agent failure code `context_overflow`; usage and held settlement unchanged |

P2 task_timeout_ms stays 300000. A longer attempt (e.g. 900000) is not only a
hosted-profile value: the v1 evaluator semantics bound it independently
(`contracts/validate.py` ControlChain rejects an original PASS whose agent exit
exceeds 300000 ms, and EvaluationResult rejects a passing agent budget with task
latency above 300000 ms), and the RunMapping `not_after` that the MCP server
and db lifecycle enforce is launch + 300 s (`launcher/__main__.py`). Raising it
needs a reviewed v1 evaluator contract change; until then a P2 attempt has one
300 s window, which a single 262K call may consume.

A P2 provider 400 is classified by its OpenRouter error message
(`maximum context length`, `context length exceeded`, `exceeds the context
window`). This is a measurement label only: the reply has no charge evidence, so
the call stays `unknown`/held exactly as before and the attempt is never
comparison-valid. An unrecognised 400 keeps its previous failure.

P2 exists because the byte bound cannot admit full-context catalogs at 262K
(the 1000-tool list alone is about 440 KB). `provider_context_limit` records the
profile's fixed input bound instead of a per-payload proof: the provider
enforces its own 262144-token context, so a prompt over the limit is a provider
error, never a silently trimmed prompt. Billing safety is unchanged: every call
reservation (`call_bound`) already charges the endpoint's full
`provider_context_tokens` at prompt+cache rates and `provider_completion_tokens`
at completion+reasoning rates, and the attempt grant prefunds 8 such calls.
Reported completion tokens are capped by the profile's `completion_tokens`.
Settlement endpoint pins are per (model, provider): P1 keeps
`<ledger_root>/endpoint-pin.json`; P2 uses
`endpoint-pin-<sha256("model|provider")[:16]>.json`. P2 is a probe profile; the
v3 strategy-budgets comparison profile `hosted_openrouter_v1` still restates P1.

Config pins endpoint/privacy/compatibility evidence hashes and upstream version
when available. Unavailable version stays null with an explicit reason. The
requested and reported model/endpoint must agree; a known pinned upstream version
must agree too. Reported endpoint needs generation/provider metadata evidence,
never inference from a display name. Identity unavailable remains explicit and
cannot support comparison. There is no hosted `model_digest` field.

HostedAdmission binds config hash, run/attempt, key reference, grant and previous
ledger hash. Evidence freshness is relative to its trusted `admitted_at` anchor:
endpoint/price, strict privacy and parameter compatibility <=3600 seconds; private
key capacity <=60 seconds; no future receipts. T043 must obtain admitted_at from
a trusted host clock immediately before durable admission, recheck ages and hash
bindings before launch, and start a new admission if evidence/settings/routes
change. Static validation intentionally does not compare with today's wall clock,
authenticate evidence, or establish any external setting's current truth.

Strict ZDR also requires separate evidence excluding Safety Retention and optional
logging. This classification does not eliminate provider legal/safety exceptions
or permitted in-memory processing. The dedicated, non-management key must have
verified lifetime limit <=10USD with no reset, no other consumer, and sufficient
effective remaining capacity under all applicable account/guardrail limits. A
resetting workspace/member allowance is not a lifetime-key limit. Key evidence
hashes are references to sanitized host evidence; never embed the response or key.

## Credential and launch boundary

HostedLaunch is for `agent run` only. It fixes UID/GID1000, exact argv, empty
additional environment, redaction registration before output admission, and four
mount targets: read-only request and separate AuthInput (mode0600), writable
output directory (0700), and read-only regular key file
`/run/secrets/openrouter-api-key` (0400). Every parent is private0700, owner1000:1000;
no symlinks, regular-file link count exactly1, key size1..4096 bytes. Sources are distinct opaque
host references, not paths, credential values or a mount instruction from a model.
T043 resolves them through trusted fixed host configuration and verifies actual
open-file/device/inode/ownership/mode/size and parent containment before reading;
avoid TOCTOU/symlink races. Host must not allow caller-controlled source references.

No key in environment, argv, prompts, AuthInput, traces or results; never mount it
into evaluator/MCP/gateway/verifier. No host ledger mount, Docker socket, parent
artifact directory or additional mount is allowed. The key stays agent-process
private, registers with the redactor before any untrusted output is admitted and
is discarded on process exit; the launcher owns file lifetime and scoped cleanup.
T044 proves effective mounts/process isolation/redaction. These static descriptions
do not update the existing historical three-mount proof. Existing host-network
residual risk remains; endpoint validation is not OS egress confinement.

## Exact accounting and durable reservation

USD API spend uses integer nanoUSD (1USD=1000000000nanoUSD), never invoice cents,
JSON float, or binary floating point. The single lifetime tranche is
10000000000nanoUSD. No extra tranche, key rotation or reset is implied. Retain raw
provider cost as a bounded plain nonnegative decimal string (<=11 integer digits,
<=18 fractional digits, no sign/exponent). Debit conversion rounds upward; the
paired integer must agree exactly. Provider key limit/effective remaining raw
decimal strings must satisfy raw lifetime limit<=10USD and raw remaining<=raw
limit BEFORE converting downward to capacity integers. Fractional nanoUSD cannot
conceal a cap excess or contradictory remaining balance. All arithmetic is exact
integer arithmetic with finite bounds. T043 must capture numeric JSON lexemes
without float round trips; safely normalize exact exponents into this bounded
plain format or fail closed if unsupported. Unsupported precision never means 0.

`token_rates_nano_usd_per_million` contains prompt/completion/reasoning/cache_read/
cache_write rates; `request_fee_nano_usd` is separately nanoUSD per request. All
fee classes must be accounted for by evidence, or admission blocks. A conservative
per-call upper bound is:

```
ceil((endpoint_context * (prompt + cache_read + cache_write)
    + endpoint_completion * (completion + reasoning)) / 1000000)
+ request_fee_nano_usd
```

The endpoint ceilings conservatively cover token/framing uncertainty; actual
requests still obey the smaller frozen settings and input-bound proof. Adding
cache/reasoning to the reservation is conservative; observed token accounting
never adds those subsets to totals again. Prefund at least8 such bounds for an
entire attempt, including retries, before the agent starts. Each serial call
journals its subreservation BEFORE dispatch, with total subreservations <= grant.
No further spending after an unknown/lost charge, even inside a funded grant.
Only a known charged transient failure permits the single same-payload retry;
it gets a new request ID, reservation and model-request budget slot.

HostedBundle includes before, reserved and after ledger snapshots. The trusted
host checks settled + outstanding + new grant <=10USD and the effective key
capacity, atomically persists and syncs `ledger_reserved` before launch, then
supplies the bounded grant. Reserved adds exactly one bound grant with zero
settled/full outstanding; after advances one more sequence, preserves all earlier
grants and settles only that grant. Hash predecessors bind both transitions;
canonical hashes use the existing integer JSON canonicalization. An admission
references the before hash; its canonical hash is then recorded in the reserved
grant, avoiding self-referential hashes. T043 implements locking/transaction,
fsync/crash recovery and cross-process exclusion in host-owned storage (SQLite or
equivalent); no agent-writable aggregate ledger or new budget service is implied.

Every prior grant must be settled before another attempt. Unknown/lost charges,
missing terminal evidence and crashes before any call journal retain the ENTIRE
remaining grant (grant minus authenticated known charges), not just the last
call bound. Timeout is never free. No metadata-only replay can release that hold.
Authenticated reconciliation is a later host operation requiring a new validated
ledger chain; this bundle does not implement a reconciliation service. Settled
known costs accumulate forever and old grants/request/generation identities cannot
be rewritten or reused. A real ledger cannot rely on a caller fabricating a new
empty sequence0 snapshot; T043 must pin its durable identity and detect rollback.

## Usage and trace collection

Each HostedCall binds run/attempt/config/admission/grant, request ID, prompt and
payload hashes, input-bound evidence, retry parent, hosted stream UUID, core agent
stream UUID and core call ID. T043 checks actual bytes, response/generation
correlation and pinned route, not only matching strings. HostedUsage records
success/failure/unknown, error class, provider/model/version/generation and evidence
hashes, prompt/completion/total tokens, reasoning/cache subsets and charged cost.
All unavailable observations stay null with an explicit typed reason. Successful
provider calls require actual cost, tokens and proven endpoint identity; known
charged failures remain in totals. Version/reasoning/cache can be unavailable;
never infer zeros. Provider tokens must fit their proven prompt/completion caps.
No success or valid comparison can hide an unknown cost or route.

A terminal `invalid_response` status/error class preserves observed route/version
drift and malformed responses without making them operationally eligible. Its
required evidence names typed issues (`route_drift`, `version_drift`,
`token_usage_invalid`, `malformed_response`) and a sanitized response hash. Actual
reported model/provider/version fields remain unchanged; never null a known
mismatch to fit the requested route. Well-formed tokens may remain for drift-only
records. Invalid or malformed token facts go into a closed map containing only
the six token field names and exact sanitized JSON scalar lexemes, each at most
128 characters. All six validated token fields then become null with explicit
`invalid_response` reasons: aggregators cannot count those raw facts as verified
token metrics. No nested JSON response/prompt/body dump is admitted. T043 must
redact all registered secret values BEFORE forming lexemes or sanitized evidence
hashes; never echo malformed body text into diagnostics. Non-scalar, oversized or
unparseable observations use `malformed_response` plus the sanitized response hash,
without truncating them into plausible token values. A hash does not prove an
invalid usage total was correct.

An invalid-response record requires comparison_valid=false and no subsequent
call. Independently validated known charged cost remains settled, including when
route or usage facts are invalid; unknown cost retains the remaining grant. Typed
invalid evidence is neither success nor a retryable transient failure. Agent
completion may follow a genuine charged transient failure only when its immediate
same-payload retry succeeds within the single retry and total request budgets;
all failed calls, generations and charges remain recorded. A final success cannot
rescue any prior permanent/unknown/invalid or unrecovered failure.

HostedTrace is a NEW separate `hosted-events.jsonl` artifact, with array-form
examples only for offline validation. T043 must teach collection/aggregation this
format explicitly; existing EventStream never accepts it. Each hosted writer uses
a fresh UUIDv4 `stream_id` distinct from the continuously running core agent's
`agent_stream_id`. Sequences/time are local and monotonic; each call records
reserved -> dispatched -> settled/unknown. A crash may preserve a final prefix
with trace_complete=false and a retained grant. Restart uses new writer/core
UUIDs and a new host-reconciled attempt; it cannot reset spend by replaying IDs.

T043 joins hosted model calls to core tool/DB Event v2 by run/attempt,
agent_stream_id and core call_id/request linkage, checks named-input UUID reuse
and sequence duplicates before aggregation, and counts each request once from
HostedUsage. It must suppress legacy local `model.*` telemetry for hosted calls;
core tool/DB events remain Event v2. Hosted latency is client request wall time,
not decoding speed. Missing usage/identity remains missing; failed/retried requests
stay counted. Provider TTFT, decoding speed, cloud GPU/energy/wattage are absent,
never synthesized from local measurements. A valid comparison does not itself
prove successful billing, a correct invoice or live adapter enforcement.

## Validation evidence and remaining gates

Run offline from a worktree root with cached pinned dependencies:

```
PYTHONDONTWRITEBYTECODE=1 .worktrees/T008/.venv/bin/python -m unittest contracts.tests.test_contracts contracts.tests.test_hosted_contracts -q
PYTHONDONTWRITEBYTECODE=1 .worktrees/T008/.venv/bin/python -m contracts.validate HostedBundle contracts/hosted/v1/bundle.example.json
PYTHONDONTWRITEBYTECODE=1 .worktrees/T008/.venv/bin/python -m contracts.validate HostedInvocation contracts/hosted/v1/invocation.example.json
```

In a nested worktree use the root checkout's absolute cached Python path.
`hosted/v1/negative-cases.json` contains synthetic mutations exercised by the new
test module. Independent adversarial tests are owned under tests/hosted_contracts.
Real credential/mount isolation, durable reservation/concurrent-crash enforcement,
provider/key/retention/compatibility truth and paid usage remain UNRUN T043/T044.

## Pre-runtime mount-stat erratum — BUG046

Mount link_count records observed OS st_nlink. Exactly1 is required for regular
request/auth/key files; applying that constraint to directories rejects ordinary
Linux directories (normally2 or more). Directory counts must be positive and
reported truthfully, not replaced with a source-reference count. Directory
symlink, containment, ownership/private-mode and exact target/source uniqueness
checks remain mandatory. size_bytes describes regular-file payload bytes; directory
0 explicitly means not applicable, not an observation of inode st_size. This
pre-runtime erratum changes no mount target, privilege or file hardlink policy;
no historical deployed proof was rewritten.

## Shared retry-count erratum — BUG048

AgentResult.counts.retries is the global inference-plus-tool retry count, bounded
by1. HostedCall.retry_of counts only model retries, so its count must be <= the
global count, not equal to it. Actual runtime collection must reconcile the tool
component with core execution failure events marked transient_tool_retry plus
the observed next retry attempt; it must not fabricate a model call or charge for
a tool retry. Core model-free verifier expected conflicts are not retries. The
model-call retry/payload/cost restrictions and the single global cap are unchanged.
