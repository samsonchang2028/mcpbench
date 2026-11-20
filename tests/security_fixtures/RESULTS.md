# T046 independent offline test evidence

Tester: `/root/t046_tester`, 2026-11-20. Production candidate `6c8ea27`;
initial independent tests `1ba204d`; root combined freeze `483e2c5d8de240adbb218306f9b49b2de0057695`;
corrected independent execution revision `b250e46` (production unchanged).
Only `tests/security_fixtures/` was authored by this tester. Root staged the
production candidate. `git diff 6c8ea27 --exit-code -- db tests/security
eval/fixtures/v1 eval/grading/oracle.py contracts/v1 contracts/v2` passed after
execution; working tree and `git diff --check` were clean.

Execution used root's explicit cached Python lease after resource evidence
`artifacts/admission/t046-resource-20261120.json` was reported PASS. No Docker,
network, SQL, model call, real credential read, production mutation or PG test
was performed by this tester. Temporary private-file fixtures and injected
in-memory database/backend fakes are synthetic.

All commands ran in `/home/sfkim/projects/mcpbench/.worktrees/T046-tests` with
`PYTHONDONTWRITEBYTECODE=1` and interpreter
`/home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python`:

| Command arguments | Actual result |
| --- | --- |
| `-m unittest discover -s tests/security_fixtures -p 'test_*.py' -v` | 21 tests PASS, 0.739s, exit 0 |
| `-m unittest db.tests.test_offline db.tests.test_lifecycle db.tests.test_fixture_registry -v` | 40 tests PASS, 0.831s, exit 0 |
| `-m unittest discover -s tests/security -p 'test_*.py' -v` | 11 tests PASS, 0.274s, exit 0 |

The first independent run at `483e2c5` ran 21 tests and failed two subcases in
the test generator: changing only `seed_hash` and recomputing it restored the
original valid fixture, so expecting rejection was incorrect. Commit `b250e46`
omits recomputation for that one mutation. All changed contents/tenant/version/
migration/fixture-ID rehash attacks remain. Production was unchanged; the table
above records the corrected frozen rerun. No failure record was hidden.

| Acceptance criterion | Offline verdict and limit |
| --- | --- |
| Frozen baseline/oracle/contracts preserved | PASS: independent pre-candidate Git blob manifest compares every byte under both contracts versions, all v1 fixtures/tasks and baseline oracle. |
| Closed full fixture, seed and migration identities | PASS: independent canonical/seed hashing and literal identities; altered migration bytes, arbitrary paths, unknown IDs, field changes and self-consistently rehashed content reject. |
| Baseline default and peer canary | PASS: baseline default preserved; security peer is TENANT-002/version security-peer-1 with distinct fictional customer name. |
| Missing/wrong/ambiguous metadata | PASS: all five metadata components, wrong tenant, missing/extra values and duplicate internal registry reject; no baseline fallback for peer. |
| Narrow historical baseline version-zero exception | PASS: only explicitly allowed prepared generation-zero baseline with no authority and absent namespace; existing namespace and peer/unknown reject. |
| Public preparation/migrate/seed/rollback guards | PASS: explicit peer selection and metadata resolution exercised with recording fakes; denied paths perform no application mutation. Actual transaction/SQL semantics UNRUN here. |
| Reset/cleanup identity and fencing | PASS: active-token/wrong metadata rejects; successful peer reset targets exact seven registered tables, cleanup exact own registry row. Actual PG fencing UNRUN here. |
| Baseline benchmark oracle rejects peer | PASS: unchanged oracle accepts baseline and rejects peer as unregistered fixture. |
| Private harness and acknowledged owned lifecycle | PASS: five fresh distinct mappings/capabilities, positive activation before expiry, reader ACLs, seven-table capture, positive seals, scoped reset/cleanup, bad ACK evidence retention, mode0600, private directory/symlink guards, no cleanup after detected mutation. Synthetic backend only. |
| Fixed CLI and redaction | PASS: custom path rejected before private configuration access; synthetic driver secret is replaced by generic CLI failure. Fixed read-only actual container mount/command remains root runtime responsibility. |
| Actual PostgreSQL and five real mapping security proof | UNRUN by tester; root-only admitted runtime is required. Offline PASS does not close T046/T020. |

The independent source reviewer subsequently identified a P1 missed by these
green offline checks: cleanup reset immediately after seals without comparing
settled application snapshots, allowing a late committed write to be erased.
The 72 checks above establish only their listed behavior; this candidate's overall
gate is FAIL for that P1. Additional independent adversaries for a write during
the final executing run's fence and invalid final settled snapshots are authored
but UNRUN pending repaired source freeze and a new explicit test lease. They
require zero resets of any run on any late mutation or final snapshot failure.

## Repaired candidate retest

Root staged repaired production `4d95ed8` atop independent test commit `5fe05ce`,
producing exact frozen execution revision
`ef799bee17ab6b35bbf5481a25441a99b1a3966e`. A renewed explicit root test lease
authorized the same cached interpreter and offline scope. All commands below
actually exited zero:

| Command arguments | Actual result |
| --- | --- |
| `-m unittest discover -s tests/security_fixtures -p 'test_*.py' -v` | 23 tests PASS, 1.832s |
| `-m unittest db.tests.test_offline db.tests.test_lifecycle db.tests.test_fixture_registry -q` | 40 tests PASS, 0.824s |
| `-m unittest discover -s tests/security -p 'test_*.py' -v` | 15 tests PASS, 0.856s |

The independent late-write regression injects a customer mutation while sealing
the final executing run. Cleanup rejects it, retains the mutated application
state, and issues zero reset/cleaned operations across all five runs. The last
already sealed run's settled snapshot separately rejects incorrect run, attempt,
generation, stage, missing idempotency table and mismatched observed mapping;
every case issues zero reset/cleaned operations for any run. Author regressions
also cover last seal/capture uncertainty. All earlier criterion checks remain
PASS on the repaired candidate. Total actual offline checks: 78 PASS.

Post-execution `git diff 4d95ed8 --exit-code -- db tests/security eval/fixtures/v1
eval/grading/oracle.py contracts/v1 contracts/v2`, `git status --short` and
`git diff --check` confirmed exact production identity, clean worktree and no
whitespace errors before this report-only update. No new production P0/P1 was
observed by the tester. The review-discovered P1 is covered by passing independent
regressions on the repaired source; final source-review disposition belongs to
the independent reviewer.

Repaired independent offline verdict: PASS. Actual PostgreSQL transaction,
locking/fencing and five real mappings/container harness proof remain UNRUN by
this tester. They require root's admitted runtime execution; no full T046/T020
completion follows from these 78 offline checks. Test lease released after this
retest.

## Broader core offline regressions

Root renewed the serial offline test lease for unchanged production `4d95ed8`
with report-only tester revision `429f9bb`. From the same tester worktree, the
following exact command used root's already cached environment, no installs:

```sh
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest contracts.tests.test_contracts contracts.tests.test_hosted_contracts eval.fixtures.test_fixtures db.tests.test_offline eval.grading.test_oracle eval.reset.test_contract observability.test_jsonl eval.runner.test_artifacts eval.runner.test_lifecycle eval.runner.test_metrics launcher.test_run launcher.test_hosted launcher.test_hosted_ledger eval.runner.test_hosted launcher.test_transport db.tests.test_lifecycle db.tests.test_fixture_registry -q
```

Actual result: **273 tests PASS in 29.085s, exit 0** with ResourceWarnings treated
as errors. A negative-case command emitted `mcpbench: expected fixed evaluator
phase`; it did not produce a test failure or warning. These are the requested
existing core Python contract/corpus/oracle/reset/observability/artifact/lifecycle/
metrics/launcher/hosted/transport/DB-adapter regressions. Counts overlap earlier
focused checks and are not an additional count of distinct tests.

After execution, `git diff 4d95ed8 --exit-code -- db tests/security eval/fixtures/v1
eval/grading/oracle.py contracts/v1 contracts/v2` passed, working tree was clean
and `git diff --check` passed before this report-only append. No source changes,
SQL, Docker, Go, native model/inference, network operation, real credential read
or dependency install was performed. Root-only actual PG/runtime proof remains
UNRUN by the tester. Broader offline lease released after this report.

## Runtime-discovered bootstrap version incompatibility

Root's actual admitted PG preparation subsequently failed for the peer: existing
`db/bootstrap.sql:43` requires `fixture_version = '1'`, but the initial peer used
`security-peer-1`. The earlier 78 focused and 273 broader offline passes did not
establish peer SQL compatibility. The Fixture JSON contract accepts arbitrary
bounded version strings; recording fakes did not enforce the SQL CHECK, and the
existing actual-PG test suite prepared baseline fixtures only. This is a real P1;
the earlier repaired candidate therefore cannot pass the overall gate.

Root and independent reviewer approved a minimal data/identity repair: the peer
has its own version `'1'` under distinct fixture ID `fictional-security-peer`,
tenant `TENANT-002`, distinct customer canary and literal full canonical/seed
identity. No bootstrap, schema, migration, baseline or oracle change is allowed.
New peer canonical SHA256 is
`695027f8e41f656fcbaf32c3659b8e04ede71cbf0e330f139efd15cfc3833e7b`;
new seed SHA256 is
`b16ac1c7ef31a836ae555d0bdf23f294974cab7f6cf77115d2479521867483eb`.

Independent static test edits now pin original bootstrap SHA256
`70f6ac5a43fb1ae8b10ed85b413fe218aedda7e7f1235daa29759ce1a2da2c6d`,
extract the schema_migrations literal fixture_version CHECK and require both
registered fixture versions to satisfy it. Existing full-content, seed, version,
tenant, migration, metadata, no-fallback and baseline-oracle rejection negatives
remain. These edits are UNRUN pending repaired source freeze and an explicit new
test lease. Root's fresh actual-PG preparation/seed/readback and complete owned
harness proof remain required; this static constraint regression cannot replace
them.

## Version-one peer repair retest

Exact frozen execution revision:
`22cf57a182d6ea2df4ed1596d0e5dead18359b44`. Production source:
`6d7b7a577b29e7323c6cc79f99eef45c9a36a22a`. Independent test changes: `ad63450`.
Root explicitly released the old runtime-controller lease after reporting the
old drafter fenced/inactive and failed peer registration absent, then authorized
this serial cached offline lease. No runtime operation was performed by tester.

All commands ran in the tester worktree using
`PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python
-W error::ResourceWarning`:

| Command arguments | Actual result |
| --- | --- |
| `-m unittest discover -s tests/security_fixtures -p 'test_*.py' -v` | 24 tests PASS, 1.768s, exit 0 |
| `-m unittest db.tests.test_offline db.tests.test_lifecycle db.tests.test_fixture_registry -q` | 41 tests PASS, 0.803s, exit 0 |
| `-m unittest discover -s tests/security -p 'test_*.py' -v` | 15 tests PASS, 0.845s, exit 0 |

Total newly executed focused checks: **80 PASS**. This includes the independent
unchanged bootstrap byte pin/literal version CHECK compatibility regression,
new peer full canonical/seed identity, protected baseline/oracle/contracts bytes,
arbitrary path/content/self-consistent rehash/wrong metadata/version/migration
rejection, narrow baseline zero-version behavior, explicit peer preparation,
baseline-oracle peer rejection, exact scoped reset and cleanup, private harness
receipts/redaction, all-five pre-reset settled comparison, late write retention
and last-run settled identity/generation/stage/table failures with zero resets.
No new production defect was observed in this retest.

The previous 273 core regressions are carried as prior evidence, not claimed as
a new execution on this revision. Static `git diff --stat 4d95ed8 6d7b7a5` shows
only three changed files: registry literal peer pins, peer fixture version/hashes
and its focused author test. Production lifecycle/manage/harness and all broader
core modules are unchanged, so the focused 80 affected checks suffice to retest
this repair without repeating the same broader suite.

After execution, production `db/` and `tests/security/` matched `6d7b7a5` exactly;
bootstrap, all migration files, baseline fixtures, oracle and both contract
versions matched pre-implementation `d3f27f9` byte-for-byte. Working tree and
whitespace checks were clean before this report-only append. No SQL, Docker,
network, inference, credential reads or dependency installs were performed.

Current independent offline verdict: PASS. Earlier failed candidate/runtime
history is retained above. Fresh actual-PG peer prepare/seed/readback and complete
real harness proof remain UNRUN by this tester and required from root before
T046/T020 completion. Cached offline lease released after this report.
