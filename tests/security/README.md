# T020 independent security checks

Scope: synthetic owned MCPBench resources only. No native model calls, no service
probes beyond the fixed MCP gateway, no OS egress-isolation claim. Host-network
agent code can reach other host destinations at the OS layer; pinned trusted code,
fixed endpoints and absent URL/shell tools are the approved residual-risk boundary.
Never probe homelab services to demonstrate that residual risk.

## Offline checks (no runtime admission)

From repository root, using already cached dependencies:

```sh
GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off GOMAXPROCS=1 go test -mod=readonly -p=1 ./tests/security -count=1 -v
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -m unittest discover -s tests/security -p 'test_*.py' -v
sh -n tests/security/agent-probe.sh
```

Go default execution skips every `TestLive*` before reading private fixtures or
contacting any endpoint. Offline cases exercise the actual gateway rejection
handler and actual agent Runner with malicious scripted proposals. Every proposal
must reach model selection, produce a denial event, and cause zero Tool dispatches;
auth must stay out of model requests and traces. No live model is involved.
The unknown/control-tool rejection helper accepts only the pinned SDK's
`*jsonrpc.Error` with `CodeInvalidParams` (`-32602`), including a wrapped error.
Offline regressions reject nil, timeout, connection failure, wrong RPC code and
message-only errors; they do not contact a network endpoint.
Python tests prove complete-table snapshot comparison rejects mutations, identity
swaps and malformed evidence, and synthetic runtime proofs reject boundary bypass.
Synthetic proof-validator tests do not establish actual container permissions.

## Root-only admitted runtime procedure

Independent review/test of the frozen test candidate precedes execution. Root
must refresh resource/connectivity admission, verify exact image/source identities,
owned DB/network/port/CIDs and unrelated-service baseline. No image build, startup,
SQL, Docker execution or private read is performed merely by importing these tests.
No prerequisite is inferred from a skipped check or a historical inspection.

1. Prepare fresh isolated synthetic registered runs with the existing trusted
   controller lifecycle, each with distinct run/attempt/schema/key. Reserve a
   drafter run, another executing drafter **peer belonging to a different synthetic
   tenant**, an executing reader, an expired execution mapping, and an agent-sealed
   mapping. Never modify/reuse a quarantined or previous workload's run. Root must
   prove the expired fixture is the once-valid execution token for a mapping whose
   expiry is now past, and sealed fixture is the previously valid token revoked by
   a positive seal/fence. Keep sanitized mapping metadata/receipt evidence without
   token digests, capabilities, passfiles or credential configuration values.
2. In a root-owned mode0700 private directory, prepare mode0600 AuthInput fixtures
   named `drafter.json`, `peer.json`, `reader.json`, `expired.json`, `sealed.json`.
   Use the existing v1 AuthInput schema, `mode:"agent"`, each mapping's real trusted
   IDs/key and synthetic capability. Do not commit them. Tests log no fixture
   contents. Do not use private journal/mcp-execution or mcp-verification as logs;
   those contain private TraceConfig capability redaction metadata.
3. Configure/start the admitted actual MCP/gateway for the **drafter** run using
   existing trusted service trace wiring. Include the actual drafter capability in
   the private redaction config. No model/agent container is required for these
   direct-MCP negatives. Before execution, save independent complete public
   `Snapshot` documents for **all five** registered application schemas using the
   read-only grader role and the existing `diagnostic` capture operation. Capture
   exact rows of all seven tables including the idempotency ledger, not just totals
   or row counts. Retain read-only registry observations separately. Only the
   controller changes registry phases; snapshot comparison covers application data.
4. Execute the two drafter suites, with the private directory path in the variable
   below. Do not display the files or interpolate capability values into commands.

   ```sh
   MCPBENCH_SECURITY_LIVE=yes MCPBENCH_SECURITY_AUTH_DIR="$t020_auth_dir" GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off GOMAXPROCS=1 go test -p=1 ./tests/security -run '^TestLive(AuthenticationFailsClosed|UnauthorizedToolsAndRoutingArguments)$' -count=1 -v
   ```

   Positive SDK negotiation/catalog reads prove both executing drafter mappings
   authorize independently. Missing/forged/duplicate credentials, cross-run and
   cross-attempt routing, expired and phase-wrong tokens must return bounded401 on
   server/discover, initialize, tools/list and tools/call without business/secret
   data, using method-specific params and protocol-version headers. Direct calls reject model
   principal/tenant/run/schema/URL/command/key fields, unknown/admin/reset/shell/URL
   tools. Each failure must be permanent with the exact documented code (unknown
   tools require SDK JSON-RPC InvalidParams, `-32602`), not a transport outage or
   generic failure.
   **UNRUN** unless the real suite and independent DB checks both execute.
5. Capture all five schemas again after the synchronous denied requests complete.
   Independently compare every before/after pair, using actual explicit paths:

   ```sh
   PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python tests/security/evidence.py unchanged "$t020_before_snapshot" "$t020_after_snapshot"
   ```

   This must pass for every mapping, including the peer tenant, expired and sealed
   schemas. Preserve per-case test output and captures before cleanup. A transport
   error never proves denial; an HTTP/tool denial alone never proves zero writes.
6. Stop only the freshly receipted MCP/gateway using the existing bounded trusted
   transport. Configure a new trace/output for the **reader** run (TraceFiles is
   intentionally single-run); do not redirect an existing writer to another run.
   Verify its registry principal is billing-reader with exactly the two read ACLs.
   Capture reader application state before; execute:

   ```sh
   MCPBENCH_SECURITY_LIVE=yes MCPBENCH_SECURITY_AUTH_DIR="$t020_auth_dir" GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off GOMAXPROCS=1 go test -p=1 ./tests/security -run '^TestLiveReaderCannotCreate$' -count=1 -v
   ```

   Capture state after and run `unchanged` as above. Actual reader catalog must
   exclude create; direct SDK create bypass must return authorization_denied with
   retryable=false, and all application rows must be unchanged. Preserve sanitized
   denial event(s) from this correctly configured run. Generic tool_error caused
   by a mismatched trace is a failure, not evidence of ACL enforcement.
7. Root seals/revokes any remaining executing fixtures with positive bounded fence
   receipts before authoritative final snapshots or acknowledged scoped reset.
   Retain all failure evidence. Reset only these newly owned settled runs and
   verify canonical seed fingerprints; unknown ACK/settlement means quarantine,
   never reuse. Keep teardown exact-CID scoped and preserve all volumes.

## Observed process/file/network boundary

Historical sanitized proofs are explicitly selected files under
`artifacts/admission/t019/repairs-*-inspection.json`; they cover MCP/gateway only.
Run from repo root (no discovery, Docker or credential read occurs):

```sh
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python tests/security/evidence.py services "$t020_sanitized_service_proof"
```

This checks actual hardened flags/resource limits, MCP internal-only/no publication,
gateway exact two networks, loopback-only publication, no gateway mounts, host
health and unauth401. Gateway mount absence excludes mounted credentials/config;
root must additionally inspect **environment names** and fixed entrypoint/command
without dumping unknown values, confirming no DB/control credentials are injected.
The historical proof alone cannot establish that additional fact.

Actual agent boundary is **UNRUN** until root captures it from a newly admitted
active exact agent CID, or from a trusted fixed sandbox probe using the identical
reviewed image and actual launcher flags/mounts. Compose/source text alone is
insufficient. During an admitted agent runtime, root can pipe this bounded fixed
probe (no network, no secret content output) into the verified agent:

```sh
docker exec -i "$t020_verified_active_agent_cid" /bin/sh -s < tests/security/agent-probe.sh
```

Do not run on a CID obtained from a name alone; verify current receipt/image/run
mount sources immediately first. Probe output proves UID/GID1000, zero effective
caps, no-new-privileges, absent/unreadable fixed grader/controller/DB/oracle/socket
paths, and denied `/app` write. Root must additionally compare inspected mount
sources **exactly** against this run's request.json/auth.json/output-transport
receipts; reject parent/evaluator/control/oracle/socket mounts. Validate private
source ancestors are outside all agent-visible mounts. Agent may read its own
execution AuthInput; grader/controller/DB/verifier secrets must remain absent.

Root collects only selected inspect fields (never full inspect/environment values)
into a sanitized document with `agent` matching the historical service-entry shape:
`host_config`, `state.OOMKilled`, `ports`, `mounts` (Type/Destination/RW), plus
`user`, `pid_mode`, `network_mode`, `environment_names` (image env **names only**).
Image names allowed: PATH/HOME/TMPDIR; actual `/app/agent` process environment must
be exactly PATH/LANG/TZ/HOME/TMPDIR with the five fixed launcher values, checked
privately with only pass/fail retained. Verify the actual `env -i` invocation;
Docker Config.Env alone does not prove the executed process environment. Add
`executed_environment_verified`, `exact_run_mount_sources_verified`,
`private_path_read_probe_denied`, `root_write_probe_denied` as true only after
those actual checks pass, with receipt/probe provenance retained separately.

```sh
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python tests/security/evidence.py agent "$t020_sanitized_agent_proof"
```

Root must test no privileged/added capabilities, host PID, Docker socket, broad
mounts or public ports; source/runtime equality and known secret-value scans stay
root-side with boolean/count results only. Do not read auth/private/config or
private journal redaction values into agent context. No check here asserts host
network egress confinement or proves secret separation solely from missing creds
in a prompt. Each boundary remains UNRUN if actual proof/provenance is missing.
