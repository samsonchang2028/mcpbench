# T046 actual PostgreSQL proof (root, 2026-11-21 record of 2026-11-20 run)

Source: reviewed `6d7b7a5` (R APPROVE, state/reviews/T046-review.md), combined
independent-test freeze `af744e5`, integrated to main as `2ac7d13` after rebase;
`db/` and `tests/security/` bytes identical to `6d7b7a5`.

Runtime evidence: `artifacts/admission/t046-runtime-retry-20261120/`.
- Fresh resource admission (`resource-admission.json`) before the evaluator image
  build `mcpbench-t046-evaluator:af744e5` (2 GiB / 1 CPU build limits).
- Fixed harness actions prepare/before/after/cleanup in separate evaluator
  containers: all exit 0, acknowledged, no monitor trigger, baseline preserved
  (`controller-cohort-result.json`). No native or hosted inference.
- Cleanup is reachable only after all five settled snapshots are captured and
  compared, so its success is the settled no-write comparison for the cohort.
- Read-only controller audit (`registry-audit.json`): drafter, peer (TENANT-002,
  `fictional-security-peer`), reader, expired and sealed runs all cleaned,
  generation 1, authority revoked, metadata matches the pinned fixtures.
- The first audit attempt used grader privileges and failed (`audit.stderr`,
  lifecycle backend refused); retained. Grader privileges were not widened.
- The earlier failed trial (`t046-runtime-20261120`, peer version vs bootstrap
  constraint, BUG056) is retained and fenced; no reuse.

Independent offline: 24 security_fixtures + 41 db + 15 security tests PASS on
`22cf57a` (tests/security_fixtures/RESULTS.md); full verify on rebased branch PASS.

Private run files under artifacts/private/ were not read for this record.
UNRUN: agent-level denied-call security tests over these mappings (T020).
