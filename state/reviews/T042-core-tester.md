# T042 — root independent core compatibility checks

Initial frozen candidate: `a44988051c62ec6859fdc138097536443aa744d8` in
`.worktrees/T042-contracts`, clean before and after execution. Root did not author
the implementation. These passing checks do not clear source-review P1 findings
BUG-043/044; acceptance requires the corrected candidate's independent gates.

Admission: `artifacts/admission/t042-offline-20261116.json` records a 60.303-second
sample, minimum24.14GiB available RAM, disk thresholds met, unchanged swap counters
and27-container status/health baseline. Cached offline checks only; no runtime,
provider/key calls, SQL, dependency downloads, image builds or credential reads.

Executed from candidate worktree:

```sh
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -W error::ResourceWarning -m unittest contracts.tests.test_contracts contracts.tests.test_hosted_contracts eval.fixtures.test_fixtures db.tests.test_offline eval.grading.test_oracle eval.reset.test_contract observability.test_jsonl eval.runner.test_artifacts eval.runner.test_lifecycle eval.runner.test_metrics launcher.test_run -q
MCPBENCH_TEST_PYTHON=/home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python GOMAXPROCS=1 GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off go test -mod=readonly -p=1 -count=1 ./...
```

- Python **199 PASS in23.976s**; the fixed CLI diagnostic is expected negative-test
  output, not a failed suite. ResourceWarnings are errors.
- Go all tested packages **PASS**, including security and existing integration
  source tests. These do not constitute an admitted live PostgreSQL/model run.
- Ten historical input/schema/example/embedded-copy SHA256s match root baseline
  `artifacts/admission/t042-frozen-inputs-20261116.json` (base7936cc9).
- Candidate `git diff --check` PASS; no unexpected worktree changes.

Independent hosted adversarial checks and source review are recorded separately.
Future corrected-revision results must be appended with their exact identity.

## Corrected candidate and integration

Root reran the same core Python command on clean frozen
`eceb345270282980bf9957aabc763ec58932c4f6`: **205 PASS in22.834s**. Go code and
historical schemas are unchanged from the independently tested a449880. Reviewer
APPROVE and independent20-adversarial PASS are separate reports.

Source integrated e368ea6/60db967/c6ff8e0; independent fixtures throughcc6b8dc.
Main contracts/Makefile exactly matched reviewed source and tests/hosted_contracts
matched independentc9d3c35 before acceptance-status documentation updates. Main
independent discovery:20PASS0.754s; HostedBundle CLI:VALID. No runtime operations.
