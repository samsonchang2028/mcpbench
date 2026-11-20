# T019 trusted deterministic launcher

This host-only launcher joins the existing evaluator, agent loop, official MCP
SDK and dedicated PostgreSQL lifecycle. The integration image replaces only the
model with a deterministic script; it never contacts native Ollama. Production
`cmd/agent` is unchanged. Scripted tag/source digest, frozen image IDs and the
`native_inference:false` marker identify the evidence honestly.

`python -m launcher --config /absolute/private/launch.json` accepts a trusted,
same-UID mode0600 JSON file beneath a mode0700, symlink-free private directory:

```json
{
  "schema_version": 1,
  "images": {
    "agent": "sha256:<64 lowercase hex characters of the scripted image ID>",
    "mcp": "sha256:<64 lowercase hex characters of the MCP image ID>",
    "gateway": "sha256:<64 lowercase hex characters of the gateway image ID>",
    "evaluator": "sha256:<64 lowercase hex characters of the evaluator image ID>"
  },
  "service_passfile": "/absolute/private/service.pgpass",
  "control_source": "/absolute/private/evaluator-control-template",
  "artifacts_parent": "/absolute/private/t019-runs",
  "scenario": "smoke"
}
```

The image ID placeholders above are explanatory, not valid runnable values. The
operator must inspect the admitted builds and supply their actual reviewed IDs.
No tag, arbitrary command, backend module, endpoint or model-supplied path is
accepted. `scenario` is `smoke`, `wrong-write`, or `lost-reply` and must match the
scripted image's build argument. The artifact parent must already be owned by the
launcher UID with mode0700. The service passfile is same-UID mode0600. The control
source contains only the approved private `database.json`, `controller.pgpass`
and `grader.pgpass` inputs described in `db/LIFECYCLE.md`, each mode0600. Actual
password bytes stay in these private files; never put them in launch JSON or
command arguments. The operator verifies DB CID/network ownership, free18081,
image identities, host UID1000 and the normal resource gate before invocation.

The launcher creates unpredictable run/attempt/key IDs, a derived registered
schema, fixed smoke task/fixture inputs and a 300-second maximum registration.
Each new run directory and its fsynced entered.json are an exclusive restart
barrier; absence of a validated complete.json means incomplete/quarantined even
if a full filesystem prevents a later diagnostic publication. Existing attempts,
including interrupted or quarantined attempts, cannot be retried or reused.
It executes prepare → agent → settle-grade → optional verifier → finalize, using
only fixed commands and narrow mounts. Evaluator result bytes are validated,
hashed, copied exactly to fixed control/result.json and retained immutably in the
journal. Each actual child has a typed ProcessExit with observed exit/reaping and
delivery status; the final ControlChain gets authoritative validation.

One monotonic post-agent anchor starts at the observed agent exit/deadline.
Transport, container startup and all later work consume the same 30 seconds;
post-agent evaluator/verifier children also get at most five seconds. There is no
resetting of that clock across phases. A bounded Docker operation that cannot
positively prove its outcome forces quarantine. No failure restarts a child or
resets/reuses an uncertain run. Exact fresh container IDs are persisted before
attach; cancellation/removal is always restricted to those IDs, without volume
flags. On quarantine, preserve those receipts and resources for operator fencing
and diagnosis. The launcher never attempts speculative reset or cleanup then.

The operator must retain all run files, including stderr and journal/quarantine
records. Only original settled evidence can permit replay, and only persisted
settlement/verification can permit reset. Missing original trace data still goes
to settle-grade for its first fence, then forces launcher quarantine. Missing or
invalid verifier evidence blocks finalize/reset. Quarantine is an incomplete run,
never a passing substitute for live evidence.

Raw execution-agent and verifier-agent streams remain separate because each
process starts its agent source sequence at1. The MCP writer spans both phases
with one sequence and local clock. Original agent+MCP snapshot streams are
validated together; verifier-agent and final full MCP streams are independently
validated before finalize. No source IDs/sequences/timestamps are renumbered.
All raw bytes and hashes retain their actual provenance. Verifier budget/call
counts remain in its own result and ProcessExit. Aggregate artifacts across every
mount/journal/log are monitored against100MiB; per-document/trace copy bounds fail
closed. The hard bounds may reject an unusually large trace rather than truncate
or fabricate records. A host filesystem quota remains useful defense against a
misbehaving child; polling is not claimed as a kernel disk quota.

## Operator commands — runtime gated and unrun by source author

After fresh admission and independent source review, build sequentially with the
operator's admitted CPU/memory flags. These commands select frozen base references
already pinned in the Dockerfiles; the operator records actual output image IDs:

```sh
docker build --target gateway -f containers/go.Dockerfile -t mcpbench-gateway:t019 .
docker build --target mcp -f containers/go.Dockerfile -t mcpbench-mcp:t019 .
docker build --target scripted-agent --build-arg MCPBENCH_SCRIPTED_SCENARIO=smoke -f containers/go.Dockerfile -t mcpbench-scripted-agent:smoke-t019 .
docker build -f containers/evaluator.Dockerfile -t mcpbench-evaluator:t019 .
```

Use the same scripted target with `wrong-write` or `lost-reply` for their separate
images/configs/attempts. The trusted driver starts fresh MCP and gateway containers from exact image IDs.
Only the gateway publishes `127.0.0.1:18081`; it joins owned `mcpbench_front` and
internal `mcpbench_db`. MCP and evaluator remain internal-only. The launcher
inspects the fresh MCP CID/image/running state and sole DB-network attachment,
verifies network ownership/internal status/subnet, and binds gateway hostname
`mcp` to that exact IPv4 with `--add-host`. Retained quarantined containers never
participate in name resolution. Gateway has no mounts or credentials and uses
64MiB/0.1CPU limits; both service startups consume the original agent deadline.
The driver verifies real gateway `/healthz`, then launches serial one-shot
children from exact image IDs. It never starts/reconfigures native Ollama or the
existing owned DB. Run from this reviewed checkout with the cached Python:

```sh
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -m launcher --config /absolute/private/launch.json
```

Expected assertions: smoke original PASS,25000-cent draft, real verifier replay
and conflict, unchanged final state, and exact seed restoration. Wrong-write
produces37500 cents and must retain original FAIL with no verifier, then a safe
seed reset. Lost-reply discards a real committed reply at the agent adapter,
retries the original key/payload once and must preserve the invoice. It is an
explicit response-loss fault, not a claim of a naturally occurring network outage.
The CLI checks expected original outcome and comparison validity; evaluator
snapshot/oracle/replay/reset evidence supplies the substantive database proof.

The additional opt-in SDK regression checks require an independently prepared,
fresh execution capability for each case, an admitted real MCP service and the
normal operation gate. They never prepare/reset/drop a run themselves:

```sh
MCPBENCH_INTEGRATION_LIVE=yes MCPBENCH_INTEGRATION_AUTH=/absolute/private/auth.json GOMAXPROCS=1 GOTOOLCHAIN=local GOPROXY=off go test -mod=readonly -p=1 -count=1 -run '^TestConcurrentDuplicate$' ./tests/integration
MCPBENCH_INTEGRATION_LIVE=yes MCPBENCH_INTEGRATION_AUTH=/absolute/private/other-auth.json GOMAXPROCS=1 GOTOOLCHAIN=local GOPROXY=off go test -mod=readonly -p=1 -count=1 -run '^TestTimeoutAfterCommittedResponse$' ./tests/integration
```

These assert matching real server invoice IDs, canonical25000 cents, and exactly
one injected client timeout after a positively acknowledged server reply. Root
must independently capture/seal each run through the approved Python backend,
assert exactly one invoice/ledger plus one canonical line of quantity2, and prove seed reset.
They are separate regression attempts, not unrecorded extra calls in the smoke
agent's comparison budget. Without explicit admission, both tests report SKIP.

## Source evidence

Cached single-core Go and pinned Python checks exercise the actual loopback SDK,
strict Event/stream parity, application SQL hooks via test transactions, secret
updates, causal ControlChain timing, typed phase transport/mounts, restart and
unknown-fence quarantine, missing traces and aggregate quota. Python launcher
unit tests use scripted backend/child evidence; they are explicitly not live SQL
or actual process/reaping evidence. Docker/static rendering, builds, actual
container launches, live regression cases and actual full-stack proof remain
operator-owned and UNRUN by this source worker. No inference was performed.


## Gateway runtime evidence (operator only, after admission)

Before launch, verify the existing DB network is internal and carries
`com.docker.compose.project=mcpbench`, `com.docker.compose.network=db`. Verify
name/subnet nonoverlap before creating the new normal bridge `mcpbench_front`
with project=mcpbench/network=front labels. Compose references both as external
networks and will never recreate the existing DB network. Preserve all prior
quarantined containers, schemas, receipts and artifacts; never reuse their runs.

Add the inspected gateway `sha256:` image ID to each private launcher config.
During the fresh attempt read `control/mcp-container.json` and
`control/gateway-container.json` to inspect only those exact CIDs. Require MCP's
sole network to be `mcpbench_db`, gateway's networks to be db+front, no gateway
mounts, and effective `NetworkSettings.Ports` to contain only
`127.0.0.1:18081 -> 8080/tcp` on gateway with none on MCP/DB/evaluator.
Verify `/healthz`, official SDK discovery/call and denied-caller zero-write
behavior through the host endpoint. Check memory/CPU usage under the new limits
and unchanged 19-service baseline; resource limits are proposed bounds until
measured. On success the driver captures separate bounded `mcp.stderr` and
`gateway.stderr` logs and stops/removes only the two fresh receipted CIDs using
one existing shutdown deadline. Any uncertain startup/shutdown remains an
incomplete attempt and retains its resources. No volume deletion occurs.

Focused source checks (no Docker, SQL or model):

```sh
MCPBENCH_TEST_PYTHON=/home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python GOMAXPROCS=1 GOTOOLCHAIN=local GOPROXY=off go test -mod=readonly -p=1 ./internal/gateway ./cmd/mcp-gateway
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -m unittest launcher.test_transport launcher.test_run -q
```

After admission, `python containers/check_config.py` validates Docker Compose's
rendered deployment without starting containers. Gateway buffers at most 1MiB
per request/response, caps headers at 16KiB and concurrent forwards at four,
and imposes a six-second hop deadline. It preserves MCP Host/Origin/auth and
content types, strips HTTP hop headers, follows no redirects, and disables
connection reuse and request replay. The actual pinned SDK loopback test uses
both real HTTP hops and verifies discovery, structured results and revocation.

## Hosted implementation (offline T043)

The explicit production entry is `python -m launcher --hosted-config PRIVATE_JSON`.
Do not invoke it before the resource/connectivity and T044 provider/key/privacy
runtime gates. It constructs `HostedLauncher`, `HostedDockerTransport`,
`PinnedEvidenceStore` and an already provisioned `HostedLedger.open(...)`.
Importing these modules performs no runtime, key read or network operation.

The closed operator JSON (`load_operator`) uses schema_version1,
kind `mcpbench.hosted-operator`, pinned images, service_passfile, control_source,
artifacts_parent, ledger_root, key_ref, key_source_root, key_file, evidence_root,
evidence_pins, hosted_config and task_id. All source roots are trusted absolute
paths, not model input; key_file is one fixed basename. The key reference must
match the ledger's durable identity. Provisioning is explicit
`HostedLedger.create(new_private_directory, key_ref=...)`; opening never
initializes or repairs missing state. Preserve the entire ledger and tip.

Evidence pins contain exactly endpoint/privacy/compatibility/key, each with
`file` equal to that name plus `.json` and `sha256` of canonical receipt bytes.
Each private 0600 receipt is a closed hosted-runtime/v1 `HostedEvidenceReceipt`:
schema_version1, kind, source, checked_at, a non-empty `collection_run_id`
(the T044 evidence-collection run) and `attestation_sha256`, and claims. Endpoint/key source is `authenticated_provider_metadata`;
privacy/compatibility source is `reviewed_operator_evidence`. Claims must equal
the exact corresponding config/admission fields checked by PinnedEvidenceStore.
These labels and pins establish declared review and file integrity; **they do
not independently authenticate provider responses**. T044 must collect and
independently review actual provenance before provisioning the trusted pins.
Fail-closed example guard: any receipt (canonical or raw sha256, or its claims),
HostedConfig or admission whose canonical hash equals any object in the
read-only `contracts/hosted/v1/*.json` examples is rejected. Every receipt must
also pass `PinnedEvidenceStore(..., attestation_verifier=...)`; the default
`reject_unattested` always rejects, so production admission is impossible until
T044 supplies a verifier authenticating the collection run and attestation.
Missing/stale proofs block admission. Tests inject fictional collectors only
through trusted code.

The aggregate SQLite ledger is host-only, serializes sessions across processes,
uses FULL synchronous transactions, stores every canonical chained snapshot and
pins its key/tranche/sequence/hash in a separately fsynced tip. A commit/tip crash
window fails closed on reopen. A reserved or unknown grant blocks every further
attempt, even if the child crashed before any call. No deletion, reconciliation
or second tranche is exposed.

Reservation is two-phase. `HostedLedger.plan_reservation` computes the exact
reserved snapshot that the invocation binds before evaluator prepare, without
committing. `before_child` rechecks evidence freshness and the unchanged ledger,
then `commit_reservation` durably commits as the last step before agent launch
(journal `hosted-reserved.json`). A failed prepare or freshness recheck strands
nothing. A committed reservation without settleable agent evidence stays
`reserved` and needs a reviewed operator reconciliation against provider-side
usage; no automatic release exists.

Settlement never trusts the agent. hosted-result.json/hosted-calls.jsonl are
written by the agent, which holds the key, so their costs (and the bundle's
proposed `ledger_after`) are recorded **unverified observations**.
`HostedLedger.settle(bundle, verifier=...)` releases capacity only when the
host verifier returns a `VerifiedSettlement` (grant id, exact nanoUSD, request
and generation ids, proof digest) matching the proposal. The default
`reject_unverified_settlement` rejects, so the grant is committed `unknown` with
its full granted amount held, blocking later admissions. `HostedLauncher(...,
settlement_verifier=...)` is the injection point; T044 must supply the
authenticated provider-side usage proof. The dedicated provider key-level
lifetime cap is the independent backstop regardless of local settlement.
`evidence/hosted-settled.json` records `ledger_hash` (committed),
`proposed_ledger_hash` and `settlement_verified`; the evaluator requires
verified settlement for comparison validity and labels unverified costs.
Restoring both trusted database and tip with privileged access defeats local
rollback detection; the independently verified dedicated lifetime provider key
cap is also required. SQLite temp/journal files stay inside the private directory.

The agent receives canonical HostedInvocation bytes **without a trailing newline**
through its existing request mount, separate AuthInput, output, and the fixed
read-only key mount. The host verifies and holds open each source inode until child
completion and passes Docker `/proc/<pid>/fd/<n>` paths for those descriptors.
Whether the daemon's bind actually resolves to the held inode is UNVERIFIED
pending T044. Only agent/run
gets the fourth mount; verifier remains model-free. Files require UID/GID1000,
exact mode0600 (key0400), regular type and nlink1; private containment parents are
0700 and symlink-free. Output directories record actual positive st_nlink;
size_bytes0 means not applicable for a directory, not its physical st_size.
Effective daemon mounts/redaction remain T044 UNRUN.

Collection retains result.json, events.jsonl, hosted-result.json,
hosted-events.jsonl and hosted-calls.jsonl in the existing output directory.
Missing AgentResult stays missing; malformed/partial evidence retains the entire
remaining reservation and makes comparison invalid.

The host cannot read or redact the key. Before publishing, it scans host-copied
agent-derived artifacts (`events/agent.jsonl`, `events/mcp.jsonl`,
`agent/result.json`, the bundle and its metrics) for key-shaped strings
(`sk-or-` prefix, long bearer tokens; raw and unicode-unescaped). A match, or an
unreadable input, publishes no bundle, settles the grant `unknown` (full hold)
when a bundle exists, journals `hosted_key_material_detected` as incomplete and
quarantines the run. The matched value is never printed or recorded. Exact nanoUSD is authoritative;
USD float metrics are presentation projections. Database grading, verifier fences,
reset and business verdicts remain independent of hosted eligibility.
