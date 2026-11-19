# T043 combined candidate — independent tester

## Frozen adb9285 wave — 2026-11-19

**Executed checks PASS; full gate remains BLOCKED by the independently reported
Go preflight accounting P1, which these passing tests did not cover.**

Candidate `adb9285911daaf4be6c9111984c03b885b2e5845` in
`.worktrees/T043-integration` combines production `6b0b9c0` (Go `321a9d4`,
host `8637939`, accepted contract errata) with independent tests authored in
`b10aadfe32d8589302a58586537bcb4d34e5b06a`. The candidate remained clean and
unchanged through this wave. Test ownership stayed under `tests/openrouter/` and
`tests/hosted_runtime/`; no production edits by tester.

Parent admitted cached offline tests under fresh evidence
`artifacts/admission/t043-offline-20261119-02.json` and granted an exclusive
serialized lease after host author release. No inference, containers, provider
requests, real-key reads or downloads ran. SQLite checks use temporary synthetic
test state, not the billing database. The lease was released after all Go results.

All commands below used candidate CWD. Actual results, all process exit 0:

```bash
MCPBENCH_T043_GO_SAMPLE=/tmp/mcpbench-t043-go-sample-20261119-resume PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest discover -s tests/hosted_runtime -v
```

**44 PASS in 1.295s, no skips.** Covers ledger lifetime/reopen/corruption/rollback,
concurrent processes, unknown holds, actual temporary source-file stat and boundary
checks, fixed agent-only key command mounts, immutable artifact joins, exact money
and tokens, strict global retry provenance, contract errata and Python wire vectors.

The actual Go sample files were read unchanged. Collection, bundle validation and
evaluator join passed with four model calls, exact cost **880 nanoUSD**, prompt
400/completion 40/total 440 tokens, zero model retries, no fabricated local model
events and no remaining charge hold. The harness checked input hashes before and
after; no recorded invocation, grant receipt, result or event was repaired.
Test-side launch metadata was synthetic, reconstructed from the original fixture
and the recorded invocation; the reservation hash had to match the unchanged
recorded invocation. This proves actual Go-to-Python artifact compatibility, not
actual container mounts or a host-origin reservation made before that Go run.

Both true and false synthetic DB/answer verdicts survive the actual Go evidence
join unchanged; an already-false evaluator comparison flag remains false.
This is the actual collector/metrics/evaluator conjunct path, **not independent
DB success proof**: the sample uses fake HTTP and fake identity and has no real
database snapshot. Business state remains independently graded elsewhere.

Four independent runtime retry tests passed: a valid marked transient failure
followed by a same-payload retry joins; unsupported global count, omitted/wrong
markers, changed tool/arguments, wrong index, wrong call, permanent/uncertain
provenance and omitted global retry count reject. Existing unknown-charge hold
tests remain separate and passed.

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest contracts.tests.test_contracts contracts.tests.test_hosted_contracts eval.fixtures.test_fixtures db.tests.test_offline eval.grading.test_oracle eval.reset.test_contract observability.test_jsonl eval.runner.test_artifacts eval.runner.test_lifecycle eval.runner.test_metrics launcher.test_run launcher.test_hosted launcher.test_hosted_ledger eval.runner.test_hosted -q
```

**239 PASS in 27.792s.** The fixed evaluator CLI diagnostic was expected negative
test output. ResourceWarnings are errors. These include the host author's P2
truthfulness regression and existing synthetic oracle/lifecycle checks.

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest launcher.test_transport -q
```

**5 PASS in 0.005s.** Total Python methods: **288 PASS**.

```bash
MCPBENCH_TEST_PYTHON=/home/sfkim/projects/mcpbench/.venv/bin/python PYTHONDONTWRITEBYTECODE=1 GOMAXPROCS=1 GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off go test -mod=readonly -p=1 -count=1 ./...
```

**All Go packages PASS**, including independent `tests/openrouter`, native agent,
MCP, billing, observability, security and offline integration source tests.
No runtime database/model proof follows from package test names. The independent
canonical test retains required non-ASCII object-key rejection and adds nested
integer `-0` normalization to `0`, with Unicode values preserved and exact hashes.

## Unresolved P1 and next wave

Independent source review found that the shared loop increments `model_calls`
before the adapter can reject a request without journaling/dispatch. A valid
7168-byte ASCII prompt can therefore yield model_calls=1 but usages/calls=0;
later preflight rejection can similarly invent an extra request after a known
charge. This makes otherwise known accounting evidence unrepresentable and causes
unnecessary holds. These passing tests do **not** clear that defect.

The Go author is preparing a narrow distinction for failures before any journal
intent. Independent regressions will cover both initial zero-dispatch and later
preflight rejection with one preserved known charge; actual samples will also
check lost reply remains an unknown charge. New source and test identities and
actual rerun results must be appended before acceptance.

Live provider identity/retention/usage truth, real credentials and effective
container isolation, billing database integration and full T043/T044 readiness
remain **UNRUN** here. No DAG status was changed by this tester.

## Preflight repair wave — 08cd69c

Frozen candidate: `08cd69c81903847e09d9c395ed9bb5c3fe15dc1e`, clean before and
after execution. Production repair was integrated in `83a76a1`; independent
regressions were authored in `9b486ba36f0f6e42a85704e11e5f714de9a5649e` and
integrated by root. The six-file delta from `adb9285` comprises Go implementation,
author Go tests and the independent Go/Python regression additions. Python
production, contracts and all other production paths are unchanged. Earlier
239+5 Python regression results are retained under their actual `adb9285` identity.

Parent explicitly admitted the next exclusive cached test lease. Command:

```bash
MCPBENCH_T043_GO_SAMPLE=/tmp/mcpbench-t043-go-sample-20261119-resume MCPBENCH_T043_GO_PREFLIGHT_INITIAL=/tmp/mcpbench-t043-preflight-20261119-p1/initial-preflight MCPBENCH_T043_GO_PREFLIGHT_LATER=/tmp/mcpbench-t043-preflight-20261119-p1/later-preflight MCPBENCH_T043_GO_LOST_REPLY=/tmp/mcpbench-t043-preflight-20261119-p1/lost-reply PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest discover -s tests/hosted_runtime -v
```

**54 PASS in 1.716s, no skips, exit 0.** The unchanged actual Go samples passed
collector, metrics, evaluator join and durable settlement/reopen:

| Actual Go sample | Requests counted | Exact charge | Durable grant after settlement |
| --- | --- | --- | --- |
| Full fake-transport workflow | 4 | 880 nanoUSD | settled, zero outstanding |
| Initial preflight refusal | 0 | 0 nanoUSD | settled, zero outstanding |
| Preflight refusal after known call | 1 | 220 nanoUSD | settled, zero outstanding |
| Dispatched request with lost reply | 1 | unknown/null; known subtotal zero | unknown, full grant outstanding |

Known preflight failures are task failures with complete accounting and may remain
comparison-valid under the frozen evaluation rules. Unknown lost reply remains
comparison-invalid. Synthetic DB/answer/task verdicts are preserved in every
case; explicit false evaluator comparison eligibility stays false.

Durable checks created **new temporary ledgers after the recorded Go executions**,
reserved using their recorded config/admission, and asserted exact equality of
both ledger-before and ledger-reserved snapshots with the sample-bound metadata.
No recorded invocation, grant receipt, event or result was rewritten. These are
actual durable accounting component checks for those exact artifacts; they do
**not** prove those newly created reservations preceded the original Go dispatch.
The trusted metadata reconstruction and fake HTTP/identity limitations remain.

The same full cached Go command documented above ran again on `08cd69c`:
**all packages PASS, exit 0**. This includes the new independent initial/later
preflight regression, which asserts failed status, exact dispatch/usage/model
counts, and preservation of the 220 nanoUSD known prior cost. Independent lost
reply and existing unknown-charge regressions continue to pass. No test assertions
were weakened. Candidate status remained clean; `git diff --check adb9285 08cd69c`
passed. Lease released after results.

At this point source review requested one further quality check: trying a fresh
next reservation on each reopened actual-sample ledger. P1 closure was held until
that positive/negative test ran, as recorded next.

## Final next-admission check — 68c9a46

Final frozen candidate: `68c9a465c943477afcc5c0c9053ce744bb9bbb02`. The only delta
from `08cd69c` is the independent test update authored in
`ac18d2cbad4d985a4a2c46fff37576815e5dec81` and integrated by root; all production
bytes and Go tests are unchanged. Root admitted an exclusive targeted lease.

The following command used all four original sample paths and performed no input
rewrites:

```bash
MCPBENCH_T043_GO_SAMPLE=/tmp/mcpbench-t043-go-sample-20261119-resume MCPBENCH_T043_GO_PREFLIGHT_INITIAL=/tmp/mcpbench-t043-preflight-20261119-p1/initial-preflight MCPBENCH_T043_GO_PREFLIGHT_LATER=/tmp/mcpbench-t043-preflight-20261119-p1/later-preflight MCPBENCH_T043_GO_LOST_REPLY=/tmp/mcpbench-t043-preflight-20261119-p1/lost-reply PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest discover -s tests/hosted_runtime -p test_go_artifact_join.py -v
```

**12 PASS in 0.790s, no skips, exit 0.** The reopened known-charge ledgers for
0, 220 and 880 nanoUSD **successfully admitted the next reservation**. The reopened
lost-reply ledger **rejected the next reservation and retained its exact snapshot**.

Each next admission has fresh run/attempt/grant IDs and current timestamps, a hash
of the actual reopened snapshot, unchanged validated config and matching key and
endpoint/privacy/compatibility proof bindings. Tests explicitly validate the
admission/config and assert current hash, proof/config/key equality and absence
of duplicate identities before attempting reserve. Thus the negative case is
an unresolved-charge hold, not a stale hash, duplicate ID or mismatched proof.
The proofs remain clearly fictional test evidence.

Final HEAD and clean status were verified; `git diff --check 08cd69c HEAD` passed.
The test lease is released. Prior all-Go and 54-method Python results carry by
the explicitly checked unchanged production/test identities; no redundant Go
execution was needed for the last Python-only assertion addition.

**Final recommendation: PASS the independent offline T043 test gate and close
the preflight accounting P1.** The earlier blocked assessment remains historical
evidence, superseded by the repair and actual results above. No remaining defect
was observed in this assigned offline scope. Actual provider identity, privacy,
key ceilings, effective deployed mounts, real database/model execution and T044
remain **UNRUN**. The orchestrator owns final acceptance and DAG status.
