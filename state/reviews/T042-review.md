# T042 independent review

Candidate: `a44988051c62ec6859fdc138097536443aa744d8` in
`.worktrees/T042-contracts`, clean at inspection. Cumulative review base:
`7936cc932eb0d22bb121bd0234c069a8450e11fa`. Includes the initial hosted contracts
and the exact raw-capacity repair. Classification: FULL, sensitive contracts,
spend/security and evaluation semantics. Verdict: **CHANGES REQUIRED**.

## Findings

### P1 — Observed route/version drift cannot be retained as a valid failed attempt

Location: `contracts/hosted_validate.py:254-259`; related closed outcome fields in
`contracts/hosted/v1/schema.json` (`HostedUsage`, `HostedResult`).

Trigger/reproduction: copy the valid bundle, retain its observed known charge,
generation and evidence hashes, set usage `status="failure"`,
`error_kind="permanent"`, result `comparison_valid=false`, agent result
`status="failed"`, and change the reported usage `provider_slug` to
`other/endpoint`. Leave requested/configured identity pinned. All charge/ledger
and trace relationships remain intact. `_bundle` nevertheless raises
`hosted reported identity drift` unconditionally. Changing reported model produces
the same rejection. A known pinned upstream version also rejects null/unavailable
or differing observed versions, even for a failed attempt.

Impact: fail-closed admission and rejecting a comparison are appropriate, but
this contract has no valid terminal bundle that preserves an actual charged
drift outcome. An adapter must discard or misstate observed identity, or emit an
invalid/unrepresentable artifact. This blocks the requirement to retain failed
attempts and honest measured facts, and cannot be fixed solely by T043 wiring.
The same unconditional observed-token cap checks also need a defined failed
representation when a provider actually violates an asserted bound.

Smallest useful fix: add a typed terminal identity/protocol failure representation
that preserves reported identity/available observations and known charges,
requires comparison ineligibility, prohibits a completed claim and further
dispatch after the violation, and retains unknown money conservatively. Keep
requested configuration/admission strict. Add valid failed-drift fixtures as well
as negative fixtures proving that the same drift cannot claim completion or
comparison eligibility. Define how malformed/contradictory reported usage is
retained through sanitized evidence without inventing normalized observations.
Malformed/contradictory token fields must be excluded from valid token metrics;
preserve only bounded typed observations and sanitized proof references. This
does not require or authorize arbitrary raw JSON/response dumps, which could
contain secrets. T043 still owns actual response sanitization/enforcement.

### P1 — A correctly recovered transient retry can never report completion

Location: `contracts/hosted_validate.py:288-289`, conflicting with the permitted
retry path at `230-234` and the evaluation plan's retained recovered errors.

Trigger/reproduction: create two serial calls within the grant/deadlines. First
usage is a known-charged `failure/transient`; second call has new call/request/
generation IDs, `retry_of` the first request, identical prompt/payload hashes and
successful complete usage. Retain both usages and all six ordered trace records;
set counts to two model calls/one retry and ledger settled cost to their sum.
With agent result `status="completed"`, the final `all(u['status'] == 'success'
...)` condition rejects the bundle, despite this being the explicitly supported
retry sequence. Changing the result to failed would misreport recovered execution;
dropping or rewriting the first usage would lose failure and charge evidence.

Impact: the contract cannot express successful recovery under its own retry
policy. It biases results against recovered attempts and invites dropped failed
requests, corrupting cost/call denominators.

Smallest useful fix: permit authenticated settled failed calls retained before a
successful final model outcome in a completed attempt; maintain the single retry,
same-payload, serial-call, complete-trace, cost and total-budget checks. Do not
permit unknown charges or terminal failed/unknown calls to claim completion. Add
a positive charged-transient/retry/completed fixture and negative tests for
dropped charges, unknown-charge retries and an unsuccessful terminal call.

## Scope and evidence

- Read root instructions, reviewer role/context pack and final clarification,
  task/DAG, migration, architecture, evaluation and hosted protocol documents;
  inspected the complete new schema, semantic validator, examples, fixtures,
  focused tests, registry changes and Makefile diff.
- Git scope is limited to `contracts/**` and the authorized Makefile test-list
  addition. `git diff 7936cc9..HEAD -- contracts/v1 contracts/v2` is empty;
  historical schema/example files are unchanged. No application, Go, launcher,
  dependency or runtime change appears.
- BUG042 repair is correct by inspection: exact rational raw limit is compared
  with 10 USD and exact raw remaining with raw limit before downward nanoUSD
  conversion. Focused cases cover `10.0000000001`, contradictory fractional
  balances with equal floors, and equal admissible fractional values.
- Fixed endpoint/model, exact provider pin, no fallback/privacy claims, finite
  8192/1024 settings, eight requests including retries, all-rate conservative
  bounds, integer nanoUSD, before/reserved/after ordering, no hash cycle,
  cross-ledger identity deduplication and conservative unknown-charge holds are
  represented. No additional spend-admission bypass was found in static review.
- Offline reference resolution inherits the registry's rejecting remote resolver.
  Closed schemas and bounded loader retain strict types/size/depth/identity
  handling. Hosted objects remain separately versioned and do not fabricate a
  local-model digest.
- Typed provider/account/secret claims are explicitly not proof of route, ZDR,
  key enforcement, actual mount isolation or durable storage. These remain
  T043/T044 gates. Hosted comparison eligibility is documented as a necessary
  conjunct of the independent evaluator verdict, not proof of invoice success.

This is static independent review. No Python test/import, runtime/container,
network, credential or private operation was executed by the reviewer. Independent
tester execution/results are separate required evidence; no passing test result
is claimed here. Only this review artifact was written. Approval/integration and
task completion remain blocked by the two P1 findings; this verdict authorizes no
workload startup, paid call or task status change.

## Successor recheck — eceb345

Current reviewed candidate:
`eceb345270282980bf9957aabc763ec58932c4f6`, clean before and after focused
reinspection in `.worktrees/T042-contracts`. Current code-review verdict:
**APPROVE**. Both original P1 findings are resolved for this revision; the
original failed-candidate findings above remain historical evidence.

Reviewed every change since `a449880`: hosted protocol, schema, semantic
validator, three usage-bearing examples, manifest hash and focused tests. No
other paths changed. Historical v1/Event v2 remain unchanged against the original
base. Actual schema SHA-256 is
`bff1ef15ac01ee0b495a7f40f62d8b80edb667cb8aa120c78d61dd34a5586004`,
matching the updated manifest.

- Original drift P1: resolved at `contracts/hosted_validate.py:269-277`.
  Actual route/version mismatch requires its matching typed issue in an
  `invalid_response` outcome. Invented drift issues without a mismatch fail.
  This outcome is terminal, cannot claim completion or comparison eligibility,
  and retains observed identity/generation and independently evidenced known
  charges. The existing unknown-charge path still holds the remaining grant.
- Invalid/malformed token facts: the closed evidence map admits only six named
  token fields, each with a maximum 128-character JSON scalar lexeme. The bounded
  strict loader rejects invalid/nonfinite JSON; a separate check rejects arrays
  and objects. No arbitrary response object or body dump is admitted. Token-usage
  invalidity or malformed response requires all six canonical token metrics null
  with `invalid_response` reasons, preventing malformed facts from appearing as
  validated token metrics. Drift-only outcomes may retain otherwise valid tokens.
  Oversized/non-scalar evidence uses a sanitized response hash and typed issue.
  The protocol explicitly requires registered-secret redaction before creating
  observations/hashes; actual sanitization remains T043/T044 work.
- Original recovered-retry P1: resolved at
  `contracts/hosted_validate.py:308-316`. Completion requires a final successful
  call. Every earlier failed call must be a transient failure immediately
  followed by its successful retry. Existing retry validation still requires a
  known charge, identical prompt/payload, new identities and the one-retry/eight-
  request ceilings. Permanent, unknown, invalid and unrecovered failures cannot
  gain completion. Both failed and successful usages, IDs and charges remain in
  the settlement sum and trace/count checks.
- Focused added cases cover valid failed route/version drift, retained known
  costs, unknown-cost holds, malformed token facts excluded from metrics,
  recovered completion and forbidden continuation/comparison claims. No new
  P0/P1 was found by static reinspection. Budget admission/raw-capacity arithmetic
  and before/reserved/after linkage are unchanged by this repair.

Reviewer execution remains read-only inspection plus this review artifact; no
Python tests/imports, runtime, network or credential operations were performed.
Author-reported counts are not substituted for independently observed test
results. Independent tester rerun and root regression results remain separate
required integration gates. This code-review approval does not mark T042 DONE
or authorize startup, credential access, provider admission or paid requests.

## Reopened prerequisite — BUG045

Current verdict: **CHANGES REQUIRED** for
`eceb345270282980bf9957aabc763ec58932c4f6`. Root's postacceptance/pre-T043
completion audit identified an additional P1 that the preceding focused approval
did not catch. Earlier findings and approval are retained as historical evidence;
they do not clear this new prerequisite. No runtime was launched.

### P1 — No permitted ingress supplies hosted execution data before the first call

Location: `HostedLaunch`/`HostedRequest` in
`contracts/hosted/v1/schema.json`, their request/launch examples, and the hosted
protocol's launch boundary. Independently reconfirmed against clean `eceb345`.

Trigger: launch an agent using the exact argv and four allowed mounts. Its
request file contains a `HostedRequest` with only config/admission hashes and
grant ID; it contains none of the actual hosted config, admission or granted
capacity receipt. The other mounts contain separate AuthInput, output and the
private API key. Environment is closed and empty. No permitted input channel
supplies the pinned provider, operational settings/rates or prefunded grant data
needed before dispatch. A post-execution HostedBundle cannot supply this missing
pre-call input.

Impact: T043 cannot implement usable hosted launch from these frozen interfaces
without inventing an undeclared channel, widening mounts/environment, hardcoding
unbound settings, or depending on future output. This is a contract prerequisite
gap, rather than a deferred adapter implementation detail.

Smallest useful fix: a closed versioned `HostedInvocation` at the existing
request mount containing task request, config, admission and one trusted grant
receipt plus reserved-ledger hash. Give it a pure validation entry point usable
before any output/usage/call exists. Bind it exactly to launch and the later
bundle, retain endpoint/provider/settings and prefunding validation, and expose
no aggregate ledger history, evaluator secrets or new mount/service. Test this
pre-call entry independently of final-output validation; reject missing/mismatched
config, admission, grant, launch or reserved-ledger identity and implicit local
fallback. Root has assigned this repair; review remains open until a new frozen
candidate and independent evidence are available.

## BUG045 successor review — ae5449f

Frozen candidate: `ae5449ff8ecbba0dc1b794f8958a2701b84c0aa3`, inspected in
`.worktrees/T042-contracts` against parent
`eceb345270282980bf9957aabc763ec58932c4f6`. Current independent source-review
verdict: **APPROVE**. BUG045 is resolved at the contract boundary for this
revision. No new P0/P1 was identified. The earlier findings and CHANGES REQUIRED
verdicts above remain historical evidence; this review does not mark T042 DONE.

- `HostedInvocation` is closed and separately registered. Its actual request,
  config, admission, own fresh reserved grant and reserved-ledger hash arrive at
  the existing request mount. Neither prior ledger rows nor final calls, trace,
  result or ledger_after are required by `validate_hosted_invocation`. Both public
  module exports reach the same shape-first semantic validation path.
- `contracts/hosted_validate.py:211` checks config/admission hashes, run/attempt/
  grant identity, evidence-hash agreement, admission-relative freshness, exact
  raw key capacity arithmetic, zero settled/full outstanding state, empty prior
  request/generation IDs, complete eight-call prefunding and public/config budget
  agreement. Closed component schemas retain fixed route/backend/settings and
  policy. The reserved-ledger hash cannot be the pre-reservation hash. Actual
  inclusion/authenticity cannot be proved from a receipt alone, and is correctly
  assigned to trusted host durable admission rather than claimed by this API.
- `contracts/hosted_validate.py:233` binds all duplicated bundle input objects
  to the invocation, the grant to the appended reserved-ledger row and the
  reserved-ledger hash to that full snapshot. Launch hashes the entire canonical
  invocation and checks the request mount size against the same canonical byte
  length. Existing canonicalization emits UTF-8 compact sorted JSON without a
  trailing newline. The protocol requires those exact bytes at the mount and
  explicitly distinguishes pretty-printed examples from mounted bytes.
- There is no hash cycle: config -> admission (which references ledger_before)
  -> reserved grant/ledger -> invocation -> launch. The invocation contains no
  launch or final-output reference. Bundle linkage retains consecutive ledger
  transitions and preservation of all past rows outside the agent envelope.
- The protocol now specifies strict bounded discriminator dispatch before key
  access, terminal rejection of malformed/unknown hosted inputs, no local retry
  fallback and an exact legacy-schema-only local branch when kind is absent.
  The verifier retains its existing model-free request contract. Four mounts,
  exact argv and empty environment are retained; no private credential value,
  oracle field, aggregate ledger history or extra service/channel was introduced.
  These are explicit T043 implementation requirements, not implemented CLI proof.
- BUG042 exact raw decimal comparisons, BUG043 invalid-response retention and
  terminal/comparison restrictions, and BUG044 retained charged transient retry
  completion logic are unchanged. The affected drift fixture now rebinds its
  invocation after changing admission inputs. The new focused cases cover
  pre-output validation, closed discriminator/private boundary, mismatched
  bindings, stale metadata, insufficient prefunding and bundle/launch substitution.
- All eleven changed paths are within contracts. Historical `contracts/v1` and
  `contracts/v2` have no diff against `7936cc9`. The hosted schema SHA-256 observed
  with `sha256sum` is
  `b53d7f57a6b8030c71570ea5324c6b69cce8bdf7604ccdd7f7bd4b0f48bec114`,
  matching its manifest. The frozen worktree remained clean during inspection.

This reviewer used read-only source/Git/hash inspection and wrote only this
appendix; no tests, Python imports, startup, private material, credential or
network operations were executed. Independent tester results and root regression
checks remain separate required acceptance evidence. Schema validity does not
prove actual mounted bytes/ownership/isolation, current-clock freshness, provider
policy or key enforcement, durable reservations, non-replay or aggregate capacity;
T043/T044 must implement and prove those gates before any hosted execution. This
source approval authorizes no task completion, startup or paid call.
