# T020 second-tenant fixture extension — approved scope

Status: user approved this reviewed scope on2026-11-20 and instructed continued
DAG execution. T046 implements it before T020. Opaque random per-run tokens remain;
no JWT transition or new agent permissions are authorized. No implementation is
claimed merely by this approval.

The required positive cross-tenant peer cannot currently be prepared:
`db.manage.fixture()` loads only the frozen baseline, `_metadata()` enforces its
exact tenant, and the evaluator's preparation/reset path preserves that fixture.
A forged token or a same-tenant peer cannot establish the missing proof.

Proposed bounded change:

- Add a second fictional security fixture with a distinct fixture identity, tenant and hashes,
  registered in a closed trusted fixture allowlist. Preserve all existing baseline
  fixture, oracle, schema and task bytes; never accept an arbitrary fixture path,
  caller-supplied seed or model-selected tenant.
- Pin a literal allowlist tuple before execution: fixture ID, canonical full-file
  hash, fixture version, tenant, migration version/hash and seed hash. Recomputing
  a modified fixture's seed hash must not make it registered.
- Extend trusted controller preparation/metadata/reset helpers to resolve only
  these registered fixtures and verify matching tenant, version and seed hash.
  Existing callers retain the baseline default. Resolve later operations from
  the locked registered mapping plus exact schema_migrations identity. Cover
  prepare, migrate, seed, rollback, reset and mark_cleaned; reject unknown,
  ambiguous or missing established metadata without falling back to baseline.
- Lifecycle reset/cleanup currently call the baseline-only oracle.registration().
  Add narrowly scoped trusted registry/identity validation for the security
  fixture in lifecycle operations. Preserve baseline oracle bytes and its strict
  rejection of this peer as a benchmark fixture; preserve normal evaluator
  preparation/grading behavior. A security fixture is not a new benchmark task.
- Add a security-only preparation harness using those public trusted helpers.
  Create fresh mappings, retain positive activation receipts, compare complete
  seven-table snapshots, seal/reset only its own registered runs. Mount this
  reviewed tests/security/runtime_harness.py read-only at one fixed path into a
  separate trusted evaluator-image test container, invoked by root with a fixed
  Python command. Do not widen evaluator build context to include tests. Only
  this control-plane container receives existing controller/grader configuration;
  the benchmark agent cannot choose the harness, arguments or mounts. Preserve all
  existing quarantines and volumes. Agent ACLs, mounts and credentials stay fixed.

Proposed surfaces: `db/fixture_registry.py`,
`db/fixtures/security-peer-v1.json`, narrowly scoped fixture resolution in
`db/manage.py` and `db/lifecycle.py`, and `tests/security/` harness/tests.
The existing evaluator image copies db/; the agent image excludes it. The new
registry must not make test-only registrations implicit or mutable at runtime.
No database migration, new DB permission, agent permission or external service
is proposed. The test-controller mount/command is an explicit part of the review.

Gates: user approval before this trusted fixture-policy change; frozen candidate
with independent review and tests for unknown/tampered fixtures, wrong tenant/hash,
unchanged baseline behavior, baseline-oracle peer rejection, complete lifecycle
identity/migration resolution and scoped cleanup; fresh admission before actual PG
execution. T020 completes only after all five real mappings and negatives pass.
If approved, add a separate prerequisite task before T020; do not hide this work
inside a passing security test or weaken its acceptance criteria.

T021 actual v2 trace verification can proceed independently. T044 and paid probes
remain blocked by T020 and the other live prerequisites.

Implementation compatibility clarification: existing control SQL requires fixture
version1. Baseline and peer each have their own version1; complete registered
identities remain distinct by fixture ID, tenant and pinned full/seed hashes.
The initial security-peer-1 literal failed the first live PG check and was fixed
without changing bootstrap, migrations, permissions or baseline/oracle bytes.
