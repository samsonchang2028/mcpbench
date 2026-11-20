# T046 independent source review

Candidate: `6c8ea27f7091ffaaf7cc93a8b1ebc00869912688`, compared with
`d3f27f9`, in `.worktrees/T046`. Review date: 2026-11-20.

Verdict: **CHANGES REQUIRED**. One open P1 prevents source approval for the
actual PostgreSQL runtime image/build gate. T046 completion remains blocked on
independent testing and admitted actual PostgreSQL proof.

## P1 — Compare settled security state before resetting

`tests/security/runtime_harness.py:199` captures only diagnostic snapshots while
four mappings still authorize execution. The subsequent unchanged comparison
therefore does not establish settled no-write evidence. In `cleanup()`, lines
221–231 acknowledge the seal and immediately call `reset_seed()` without
capturing or comparing the now-settled application state.

Trigger: an application write commits after that run's `after` diagnostic
snapshot and before or while the cleanup seal settles its transactions. The seal
can acknowledge successfully, reset deletes the write, the reset fingerprint
matches, and cleanup returns success. The retained before/after snapshots never
show the write. This misses a security regression and destroys its database
evidence. It conflicts with the architecture/evaluation rule that diagnostic
snapshots cannot establish an authoritative PASS and that settled evidence must
precede reset.

Smallest useful repair: after acknowledged seals, capture, validate and persist
complete `agent_only` settled snapshots and compare their seven application
tables with retained before/after snapshots before permitting reset. Seal and
check all five owned runs before resetting any, so a failure preserves the whole
security cohort. Add a scripted backend case that mutates a table during seal;
the settled comparison must fail and no reset may occur. Unknown seal/snapshot
outcomes must retain evidence and prohibit automatic cleanup/replacement.

## Other inspected invariants

- The seven-file diff does not modify the protected baseline fixture corpus,
  baseline oracle, contracts, migrations, Go/auth code, dependencies, Dockerfiles
  or launcher. Candidate HEAD matched the supplied revision and its worktree was
  clean at inspection.
- The closed frozen identity tuple pins full canonical fixture content, tenant,
  fixture version, migration version/hash and seed hash for baseline and peer.
  Self-consistently rehashed fixture content cannot satisfy the literal pins.
  The peer has distinct fictional customer-name canaries.
- Fresh peer preparation requires explicit fixture selection; later scoped
  preparation/seed/migration/rollback/reset/cleanup paths validate registered
  identity. The baseline zero-version exception is limited to migrate/rollback,
  prepared generation zero without authority, baseline tenant and absent schema.
  Existing-schema metadata loss and missing peer metadata fail closed.
- Lifecycle peer reset/cleanup bypass only the baseline-specific oracle fixture
  registration, retaining trusted scope, schema binding, mapping lock,
  transaction, inactive phase, metadata and fingerprint checks. The unchanged
  benchmark oracle still rejects the peer.
- The harness creates fresh owned run identities, random opaque capabilities,
  private files, positive activation evidence, bounded expiry and exact seal
  receipts; fixed CLI actions have no process/network/Docker interface and
  suppress sensitive exception output. The fixed read-only mount and controller
  container remain root runtime responsibilities, not proven deployment facts.

## Evidence limits

Read-only static review; no tests, compilation, SQL, Docker, network operations,
private artifact reads or production writes were performed. Author-reported 51
offline checks are not independently rerun evidence. Independent tester results
and actual PostgreSQL identity/lifecycle/fencing/harness proof remain outstanding.
No runtime startup, image build, integration or DONE claim is authorized by this
review. Re-review the repaired frozen revision and its affected tests.
