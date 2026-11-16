# T020 focused error repair — independent review

Candidate: `d71e257f9772fa97c3d3ac1eb695a9aba03b8f00`.
Parent: `0176e3d825407102e8019864652e18bd99ac90b7`.
Worktree: `/home/sfkim/projects/mcpbench/.worktrees/T020`.
Verdict: **APPROVE**, scoped to source integration of the complete six-file `tests/security/` candidate at the revision above, including baseline `0176e3d` and its focused two-file repair. No open P0/P1 findings from read-only source review. This is not T020 completion or runtime admission.

## Findings and checks

- `tests/security/negative_test.go:32–35`: `errors.As` requires the pinned SDK's structured `*jsonrpc.Error`, guards typed nil before dereferencing, and compares exactly `CodeInvalidParams`. Wrapped expected errors pass; nil, typed nil, deadline, connection refusal, another JSON-RPC code, and a text-only imitation fail. The live unknown/control-tool branch now uses this check, so a failed connection or timeout cannot satisfy that denial assertion.
- Verified against locally cached `github.com/modelcontextprotocol/go-sdk@v1.8.0`: `jsonrpc.Error` aliases `jsonrpc2.WireError`, `CodeInvalidParams` is `-32602`, and `mcp/server.go`'s unknown-tool path returns that exact structured error. The project dependency remains pinned to v1.8.0; no dependency changes are introduced.
- `tests/security/negative_test.go:202–236`: all eight bad-auth cases now exercise `server/discover`, `initialize`, `tools/list`, and `tools/call`. Discovery uses the actual SDK-selected latest protocol `2026-07-28`, its `_meta` field names, and the matching HTTP protocol header. Legacy initialize/list/call use `2025-11-25` and method-specific parameters. The SDK source confirms the modern discovery request shape. The real server authenticates before handing requests to the stateless SDK handler. Transport/read failures and any response other than bounded HTTP 401 fail; disclosure checks remain intact.
- Live entry points still reach `admitted` before fixture reads or endpoint calls. The helper regression cases add no network operations. The README retains independent review/testing, fresh admission, actual runtime proof, independent before/after snapshots, and explicit UNRUN labels; it does not equate protocol denial with zero writes or static checks with runtime isolation.
- Diff scope is exactly `tests/security/negative_test.go` and `tests/security/README.md`; candidate worktree was clean at inspection.

## Evidence limits and remaining gates

No test compilation/execution, runtime/network operations, or private/configuration reads were performed for this review. Independent cached offline validation remains the tester's gate. Actual authentication/tool negatives, independent zero-write DB evidence, and actual agent boundary proof remain UNRUN until the root executes the admitted procedures. This approval authorizes no service/model startup and makes no claim that live T020 is complete.

## Expanded baseline review for source integration

At root's follow-up request, also read all six frozen candidate files in full:
`README.md`, `negative_test.go`, `agent_test.go`, `evidence.py`,
`test_evidence.py`, and `agent-probe.sh`. All are regular tracked files; the probe
alone is executable. The approval above includes this baseline review.

- Agent negatives use the real Runner and scripted malicious proposals, require two model interactions and the attempted call count, and independently count zero tool dispatches. They check synthetic capability/key exclusion from model requests and traces and require a failure event. This tests the dispatch seam without contacting a live model or interpreting malicious command text.
- Snapshot comparison validates both complete Snapshot contracts, all seven tables, run/attempt identity, and exact normalized row contents. It preserves duplicates and values while ignoring row ordering. Its regressions reject table mutation, identity changes, missing tables, and duplicate JSON keys. It does not replace root's independent capture/provenance obligations.
- Sanitized runtime validators require hardening/resource/publication/mount invariants and explicit root-verified evidence of actual process environment and exact mount sources. They do not collect state or open private files themselves. README explicitly requires root to verify added capabilities, gateway environment/command, exact receipt provenance, and active CID identity; a synthetic validator pass is not runtime proof.
- The opt-in shell probe has fixed local paths, fixed permission checks and no network or secret-value output. Its only mutation attempts a fixed probe file under `/app`, removes that exact file on unexpected success, and fails. README limits execution to a newly admitted, verified owned agent and retains the host-network residual-risk qualification.
- Live reader authorization checks require the positive reader catalog and exact permanent `authorization_denied`; denied-call procedures require actual snapshots, proper trace routing, revocation/fencing and scoped cleanup. Missing actual proof remains UNRUN.

Root separately reported independent frozen-candidate validation: Go malicious11,
specific-error8 and gateway7 passed; live3 skipped; Python5, shell syntax and diff
checks passed. These are root-reported results, not executions performed by this
reviewer. No broader live-security or task-completion claim follows.
