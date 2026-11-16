# T021 stream repair — root independent core tests

Candidate: `137313026b74a5fe6143799cbf785e86ce36030d`, frozen clean in
`.worktrees/T021-metrics`. Root did not author this implementation. Source review
and independent adversarial telemetry tests are separate gates. These results
apply to this revision only; they do not establish task/runtime completion.

Cached offline admission evidence:
`artifacts/admission/repairs-20261115-offline.json` (60-second sample, RAM/disk,
zero swap activity and unchanged container status/health). No service startup,
model inference, hosted requests, SQL, dependency installation or image builds.

Executed in the candidate worktree:

```sh
MCPBENCH_TEST_PYTHON=/home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python GOMAXPROCS=1 GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off go test -mod=readonly -p=1 -count=1 ./...
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -W error::ResourceWarning -m unittest contracts.tests.test_contracts eval.fixtures.test_fixtures db.tests.test_offline eval.grading.test_oracle eval.reset.test_contract observability.test_jsonl eval.runner.test_artifacts eval.runner.test_lifecycle eval.runner.test_metrics launcher.test_run -q
```

- Go: PASS for every tested package; includes agent, billing, gateway, MCP,
  Ollama client, store, writer, integration and scripted CLI. Live PostgreSQL
  checks remain gated; this does not claim an admitted live integration run.
- Python: 178 tests PASS in 21.757 seconds. Negative CLI cases emit an expected
  fixed diagnostic; the suite exits zero. ResourceWarnings are errors.
- Distinct independent telemetry regressions are reported separately in
  `T021-stream-tester.md` once the test author finishes their frozen run.

Open source-review findings, if any, take precedence over these passing checks.
