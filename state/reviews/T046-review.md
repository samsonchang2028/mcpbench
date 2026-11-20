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

## Affected re-review — repaired source APPROVE

Reviewed repair: source `4d95ed8fb2aafe2110901b6a2acc605b15ef9af1` against
`6c8ea27f7091ffaaf7cc93a8b1ebc00869912688`. Combined candidate
`ef799bee17ab6b35bbf5481a25441a99b1a3966e` in `.worktrees/T046-tests` contains
identical source plus independently owned tests/evidence files; its HEAD and
clean worktree were inspected. Date: 2026-11-20.

**Source verdict: APPROVE. The P1 above is resolved; no open P0/P1 source
findings remain.** This supersedes the initial source verdict for these exact
revisions. It satisfies only the independent source-review prerequisite for a
root-controlled actual PostgreSQL image build/runtime admission. It does not
itself grant resource admission, startup permission, integration or completion.

The repair seals the complete five-run cohort first, checking exact run/attempt,
status/fence/phase/generation, positive commit acknowledgment, zero in-flight
operations and inactive mapping authority. It then captures all five settled
snapshots, validates returned mappings against the owned sealed mappings, checks
all seven tables, and uses the existing oracle binding helper to check snapshot
identity, stage, generation and capture time against the positive seal receipt.
Snapshots are persisted before comparison. Both retained diagnostics must bind
the same run/attempt, diagnostic stage and null settlement generation and match
the settled table content. No reset is reachable until all captures and all
comparisons pass. Thus late commits before/during the fence remain observable,
and last-run failures cannot erase earlier runs.

Author tests add mutation during seal, last new seal uncertainty, last settled
capture uncertainty and misbound final snapshot cases, all asserting zero
reset/cleanup on failure. The independent harness tests additionally inject a
write during the last executing run's seal and six faults in the last settled
capture: run, attempt, generation, stage, missing table and returned mapping.
These are useful adversarial tests of the reported failure and cohort ordering,
not only assertions mirroring successful implementation. Source inspection found
no additional change in the previously reviewed registry/database surfaces.

This re-review was static and read-only apart from this report. No tests,
compilation, SQL, Docker, network, private artifacts or production writes were
performed. Author-reported repaired offline checks remain author evidence;
independent execution must identify its exact combined freeze. **Full T046
acceptance remains BLOCKED on required independent checks and actual admitted
PostgreSQL/five-mapping harness proof.** No T046/T020 DONE claim follows from
source approval.

## Read-only resource-policy assessment before PG build

Evidence inspected: `artifacts/admission/t046-runtime-20261120/resource-admission.json`,
timestamp `2026-11-20T16:54:18.292979+00:00`, SHA256
`db505d6e7b49ce7d1fb362f11b1d7695435a5cf0c275d9663087aa726bacb7ba`.
Policy: `docs/IMPLEMENTATION_PLAN.md:55` requires at least 20 GiB available RAM,
20 GiB filesystem free space and **no sustained** swap-in/out over a 60-second
sample. Its stop rule at line 78 specifies swap persistence over three samples.
Neither provision requires zero swap activity in every interval.

The retained raw data has 31 samples (30 intervals). Elapsed monotonic time is
`7097716.889098740 - 7097656.856691218 = 60.032407522` seconds.
Only zero-based sample 16 to 17 changes a swap counter: `pswpin` increases
`775070 - 775067 = 3` pages; `pswpout` remains `2583915` throughout. All earlier
16 intervals and all later 13 intervals have zero delta. The maximum consecutive
active-interval count is therefore one. With 4096-byte pages this is 12,288 bytes
(12 KiB); page size is not independently recorded in this JSON, and the policy
assessment depends on persistence rather than that byte conversion.

Minimum recorded available RAM is `25693560832 / 2^30 = 23.928993225` GiB.
Both recorded project and Docker free-space values are
`227078742016 / 2^30 = 211.483558655` GiB. These exceed their 20 GiB thresholds.
There is no model operation in the recorded scope. The JSON lists 31 container
baseline identities and records `checks.baseline=true`. It does not contain a
second inventory or per-sample health comparisons, so the review can verify that
reported result but cannot independently reconstruct longitudinal health
stability from this file alone; root retains responsibility for the underlying
comparison evidence and all remaining admission requirements.

**Assessment: the observed isolated swap event satisfies the existing
no-sustained-swap criterion. A resample is not required solely because of these
three pages.** This applies the recorded policy without changing its threshold.
The sampler's stricter `checks.swap=false` and top-level `pass=false` remain
unaltered as original evidence; this explicit assessment explains the difference
instead of rewriting a failed record. It is not an unconditional overall runtime
admission or an inference that all other resource/connectivity/ownership gates
passed. Root must ensure immediate-before-work freshness and continue the
existing monitoring/stop rules.

No live host sampling, Docker, SQL, network, private configuration, source writes,
build or startup was performed in this assessment; only the named safe resource
metadata, policy and this report were accessed.

## Runtime-discovered P1 — peer version violates frozen bootstrap constraint

Root reported that admitted actual PostgreSQL baseline prepare/activation
succeeded but peer prepare failed. Independent read-only source inspection now
confirms the compatibility defect: `db/bootstrap.sql:43` declares
`fixture_version text NOT NULL CHECK (fixture_version = '1')`, whereas repaired
source `4d95ed8` / combined `ef799bee` pins peer version `security-peer-1` at
`db/fixture_registry.py:38`. `db/manage.py:164` inserts that literal peer version
into `schema_migrations`. A database initialized from the frozen bootstrap must
reject that insert; fake backends did not enforce this SQL constraint. Actual
deployed constraint-query evidence is pending root's diagnostic, not observed by
this reviewer.

**Verdict returns to CHANGES REQUIRED: this P1 withdraws the preceding source
approval for additional build/runtime progression until repaired and re-reviewed.**
The successful baseline path and offline checks do not establish peer readiness.
The earlier settled-snapshot repair remains sound, but is insufficient to close
this separate compatibility failure.

Minimum compatible repair: use peer's own fixture version string `'1'`, retain
its distinct fixture ID, TENANT-002 and fictional positive canaries, and recompute
then literally pin its full canonical and seed hashes. `contracts/validate.py:173`
includes fixture version in the seed hash, so both peer hashes must change.
Keep bootstrap, migrations, baseline corpus, oracle, contracts and permissions
unchanged; relaxing the SQL constraint would expand the approved database scope.

This is a compatibility clarification, not a new architecture or authentication
design: fixture versions identify revisions within a fixture ID, and the closed
complete identity remains distinct even when both fixtures' version strings are
`'1'`. Root must explicitly amend the context/shared-interface expectation of
`security-peer-1` and any requirement interpreted as globally distinct version
strings. Record the reason and retain the runtime failure. The approved isolation
and immutable complete-identity requirements stay intact.

Required regression evidence: an independent compatibility check grounded in the
actual `db/bootstrap.sql` schema definition must reject a registered fixture
version incompatible with its existing constraint, rather than trusting a fake
that accepts any string. Also retain independent whole-identity/tamper/baseline
tests with the new peer pins, and prove fresh peer preparation using actual
PostgreSQL after the repaired freeze and fresh admission. Existing uncertain or
failed runs must remain fenced/quarantined under root control, with no automatic
reuse or evidence-erasing reset. Full T046/T020 remain incomplete.

No implementation, test execution, runtime, SQL, network or private evidence read
was performed for this finding; only public source and this review report.

## Affected re-review — bootstrap-compatible peer source APPROVE

Reviewed source freeze `6d7b7a577b29e7323c6cc79f99eef45c9a36a22a` against
`4d95ed8fb2aafe2110901b6a2acc605b15ef9af1`, and combined candidate
`22cf57a182d6ea2df4ed1596d0e5dead18359b44` in `.worktrees/T046-tests`.
The combined HEAD was exact and clean when inspected; its difference from the
source freeze consists only of the independent `tests/security_fixtures/` files.

**Source verdict: APPROVE; both reported P1 defects are resolved in this source
freeze, with no open P0/P1 source findings.** The three-file version repair
changes only the peer version to `'1'`, its canonical/seed literal pins and the
focused author registry test. Bootstrap, baseline, oracle, contracts, migration,
permissions and previously repaired harness code remain unchanged by this repair.

New peer canonical SHA256:
`695027f8e41f656fcbaf32c3659b8e04ede71cbf0e330f139efd15cfc3833e7b`.
New peer seed SHA256:
`b16ac1c7ef31a836ae555d0bdf23f294974cab7f6cf77115d2479521867483eb`.
Peer version `'1'` satisfies the actual unchanged bootstrap literal constraint.
The full registered identity stays distinct through fixture ID, TENANT-002,
canonical hash and seed hash; registry resolution still compares the complete
metadata tuple with tenant binding and rejects zero or multiple matches. Sharing
the version string alone cannot cause baseline/peer ambiguity or fallback.

The independent regression is grounded in the actual bootstrap bytes: it pins
their SHA256, extracts the fixture-version constraint from the
`schema_migrations` table definition and verifies both registered fixtures against
the allowed literal. Independent canonical and seed hashing tests were updated
to the new explicit pins. These checks address the fake-backend blind spot and
would reject the prior peer version. Static review does not assert their
execution result; the exact combined freeze still needs independent execution.

Root's main `state/task-context/T046.md` still states
`peerTENANT-002/versionsecurity-peer-1` at this inspection. Root must reconcile
that shared-interface text and any globally-distinct-version wording with the
documented per-fixture version `'1'` compatibility clarification before the
next runtime/integration handoff. No database policy or authorization expansion
is needed for that clarification.

This source approval restores the independent review prerequisite for root's
separately gated build/runtime process. It does not erase the failed live trial,
authorize reuse/reset of its runs, establish independent test PASS, or establish
actual PostgreSQL peer readiness. Required fresh-run PG proof and complete
T046/T020 runtime acceptance remain outstanding. No execution, SQL, Docker,
network or private evidence reads occurred in this re-review.
