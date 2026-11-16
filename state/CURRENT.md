# Current state — deterministic vertical slice accepted

## Planning amendment — 2026-11-15

User confirmed GPT-OSS-20B via OpenRouter first; $10 aggregate initial ceiling,
strict ZDR, exact provider pin/no automatic fallback; Ollama optional and untouched,
Sonnet deferred. User owns Altair graphs; first collect repeated full-context invoice
data and sanitized CSV/JSON. See docs/OPENROUTER_MIGRATION.md. This is documentation
authorization only. The user subsequently resumed the goal and explicitly approved
integrating these documents only: "Integrate docs only; I’ll own the fixes."
This grants no runtime startup or paid-call authorization.

21/45 DONE: T001–T019,T040,T041. Reviewed T041 content integrated at 95ba670;
all 12 frozen file hashes matched independent R APPROVE/V PASS evidence, and root
rechecked all 45 DAG nodes/references/cycles before integration. See
state/reviews/T041-planning.md and state/handoffs/T041.md.
T020 BLOCKED on missing live evidence. The user subsequently requested the two
focused repairs. Source false-pass P1 and discovery coverage fixed by security_fix
at d71e257, integrated at 41adcb2 after independent R APPROVE and root offline V
PASS. Reports: state/reviews/T020-error-repair-{review,tester}.md. Three live
security suites remain SKIP/UNRUN; no startup or live proof is inferred.
T021 IMPLEMENTING: stream_fix owns the UUID Event v2/correlation repair inside
.worktrees/T021-metrics; stream_regressions owns only a new independent telemetry
regression file in .worktrees/T021. No overlapping writers. Candidate not accepted.
Candidate1373130 passed independent all-Go/178-core-Python/40-telemetry checks,
but source R found BUG-041: source partitioning breaks external interruption
correlation and recursively loses failure summary/control result. Review is
CHANGES REQUIRED; author repairs in the same lane before a new independent gate.
T042 dependency-READY but not dispatched; T043–T045 WAITING. Hosted adapter,
credential/provider/privacy/spend proof and inference remain unimplemented/unrun.
The bug log is docs/BUGS.md; root owns metadata and all admission/integration.
The focused fixes authorize offline source/test work only; runtime remains gated. No inference
since T040 harmless native probe is claimed by the preserved evidence below.

## Historical accepted integration evidence

T019 source127e06a integrated through ecd5d89, application bytes identical.
Source R/V cleared all findings including real quota P1; full offline Go and190
Python plus96 affected/actual100MiB checks passed. Runtime independent auditPASS:
three actual CLI scenarios smoke/wrong-write/lost-reply, two direct SDK concurrency/
timeout-after-commit regressions, positive state assertions/expected failures,
replay unchanged, exact seed resets, five cleaned registries and revoked tokens.
Root checked all6 full manifests/57 raw logs tool-side without secret display.
Reports and scope limitations in state/handoffs/T019.md and state/reviews/T019*.

New owned front9a3f9a21/mcpbench_front172.20.0.0/24; gateway image6ee4a033,
updated MCPfd0db733/evaluator58d942dd/three scripted IDs in repairs-images.json.
Gateway alone published12718081, no mounts,64MiB/.1CPU; sampled1.992MiB notpeak.
All success services removed by exactCID after logs/fences/reset; owned DB86a17f3d5a78
healthy. Old quarantined MCP6ecae489 plusfailedMCPaecc219b/gatewaybe3f8233 stopped
and retained with schemas/volumes. No reset/reuse/deletion of quarantines.
Final19 baseline unchanged; nativeOllama/GPUdrivers untouched.

Audit read of private journal/mcp-execution andmcp-verification exposed already-
revoked synthetic capabilities to auditor context. No values in report; no DBpw/
productionAPIkey opened. Treat those files as private and exclude future reads.
Current-state verification proves all five completed scopes cleaned/revoked.
User edits docs/architecture-diagram.html deletion, WORKFLOW.md/assets are unrelated;
preserve, never stage them. Next source work uses disjoint tests/security and
telemetry lanes; root retains all shared code/runtime/status ownership.
