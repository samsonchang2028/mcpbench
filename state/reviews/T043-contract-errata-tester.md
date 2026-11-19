# T043 contract errata — independent tester

Verdict: **PASS for the BUG046/BUG048 contract errata only**, 2026-11-19.
No full T043 acceptance or runtime enforcement claim follows from this report.

## Candidate and admission

- Frozen candidate: `8fc6adbbf1debaadaf42d075c26e3270ead4ac9f` in
  `/home/sfkim/projects/mcpbench/.worktrees/T043-contract-fix`.
- Diff base: `5a7a77fb71af1451bec84be7256c276fcf8aded7`; inspected all seven
  changed files. Candidate HEAD and clean status verified before and after tests.
  `git diff --check 5a7a77f 8fc6adb` passed.
- FULL independent tester role; read AGENTS, tester instructions, T043 context,
  evaluation plan, contract instructions, and token-efficient-coding skill.
- Parent explicitly admitted cached offline Python after the passing fresh
  `artifacts/admission/t043-offline-20261119-02.json` gate: 60-second sample,
  RAM/disk thresholds passed, zero swap delta, unchanged 27-container baseline.
  No tests ran before admission. Parent held the other test workers during this
  test lease; lease released after all three suites completed.
- Sole added test file:
  `.worktrees/T043-tests/tests/hosted_runtime/test_contract_errata.py`, SHA-256
  `bf13ceb5b5bc4a5c133a53c5d83fff8ec1fa0e5872fa9dbaec7bc4a684574758`.
  Test worktree base is `5a7a77f`; other existing untracked test directories belong
  to the other T043 assignments. No production source was changed by this tester.
- Hosted schema SHA-256 is
  `636f84c266837696332ee7cdd7e33046f57b58a8d0d4dbaddd719b65f1735f10`,
  matching the candidate manifest.

## Commands and actual results

All Python commands ran sequentially from the frozen candidate worktree above,
using the root cached interpreter, without installation or downloads.

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest discover -s /home/sfkim/projects/mcpbench/.worktrees/T043-tests/tests/hosted_runtime -p test_contract_errata.py -v
```

**PASS: 9 tests in 0.113s, exit 0.** Import-origin assertion proves the candidate
contracts were used, rather than the test worktree's older contracts.

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest contracts.tests.test_contracts contracts.tests.test_hosted_contracts -q
```

**PASS: 59 tests in 2.898s, exit 0.** Includes registered examples, manifest
hash checks and existing negative cases.

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -W error::ResourceWarning -m unittest discover -s /home/sfkim/projects/mcpbench/tests/hosted_contracts -v
```

**PASS: 23 tests in 1.143s, exit 0.** Includes the ten independently pinned
historical v1/Event v2/schema-copy and invoice fixture/example SHA-256 checks.
Total: **91 tests PASS**, with ResourceWarnings treated as errors.

## Criterion-level evidence

| Criterion | Result | Observed evidence |
| --- | --- | --- |
| BUG046 truthful positive directory link count | PASS | Real temporary directory with a child uses its unmodified OS `st_nlink`; standalone launch and full bundle validate. Positive boundary values 1, 2, 3 and maximum interoperable integer validate. |
| Regular-file hardlink policy preserved | PASS | A real two-link fictional file supplies observed `st_nlink=2`; each request/auth/key mount rejects it in both launch and bundle validation. |
| Invalid link counts reject | PASS | Directory zero, negative, bool, float, string, null and oversized integer reject. |
| Directory protections preserved | PASS | Symlink, permissive mode/parent mode, wrong UID/GID, read-only output, wrong kind, and duplicate source reference reject. |
| BUG048 global counter permits tool-only retry | PASS | One model call plus global retries=1 validates with two tool calls; model call list, hosted usage, trace, settlement ledger and costs remain byte-content equivalent to their original objects. |
| Model retry is bounded by global count | PASS | Independently constructed known charged transient model retry validates with global retries=1; retries=0 rejects. |
| Single combined retry cap remains | PASS | Global retries=2 rejects for both no-model-retry and model-retry fixtures; malformed counter types also reject. |
| Model retry restrictions preserved | PASS | Changed payload, wrong retry target, and permanent prior failure reject; existing independent suite also retains unknown-charge and serial/eight-call checks. |
| Historical compatibility | PASS | All ten pinned historical hashes match; focused existing suites pass. No v1/v2 historical path appears in candidate diff. |

No defects were observed in the assigned contract scope. HostedBundle has no core
tool event stream, so its acceptance of a tool-only global retry establishes the
intended model-component inequality, not proof that an actual tool retry occurred.
The protocol explicitly leaves reconciliation with core transient-tool failure and
next-attempt evidence to the runtime collector.

## Limits

Runtime collector retry reconciliation, host mount inspection/containment,
credential isolation, durable ledger integration, Go/native regressions, live
provider/model behavior, DB integration and full T043 acceptance are **UNRUN in
this focused errata pass**. No network, Docker operation, inference, SQL, real-key
read, dependency installation or production write was performed by this tester.
The orchestrator owns integration and DAG status.
