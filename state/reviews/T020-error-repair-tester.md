# T020 error-check repair — independent offline tester

Frozen candidate: `d71e257f9772fa97c3d3ac1eb695a9aba03b8f00`, parent `0176e3d`,
in `.worktrees/T020`. Root executed these checks independently of `security_fix`,
which authored the repair and paused edits. Candidate was clean before/after.

Verdict: **PASS for the offline repair checks only. T020 live acceptance remains
BLOCKED/UNRUN.** Source review is separate.

Resource admission: `artifacts/admission/repairs-20261115-offline.json` records
60.263 seconds, minimum 24.14 GiB available RAM, adequate project/Docker disk,
unchanged swap counters and the same 27-container status/health inventory.
This admits cached offline checks only, not startup, inference or paid requests.

Executed from the frozen worktree:

```sh
MCPBENCH_TEST_PYTHON=/home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off GOMAXPROCS=1 go test -mod=readonly -p=1 ./tests/security -count=1 -v
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -m unittest discover -s tests/security -p 'test_*.py' -q
sh -n tests/security/agent-probe.sh
git diff --check
```

- Go PASS (`0.182s`): 11 malicious Runner proposals caused zero tool dispatches;
  eight error-classification cases correctly accepted exact/wrapped expected
  JSON-RPC rejection and rejected nil, typed nil, timeout, connection failure,
  wrong RPC code and a message-only imitation; seven gateway rejection cases pass.
- Python PASS: five evidence-validation tests (`0.122s`).
- Shell syntax and whitespace checks PASS.
- Three live suites explicitly SKIP. No private fixtures, server calls, SQL,
  container startup, model calls or hosted requests were used.

Discovery coverage is authored in the gated live matrix but its actual admitted
execution is UNRUN. These checks do not establish effective agent mounts,
credentials/process isolation or unchanged real database state after denials.

Integration: baseline tests integrated at `0af4fa6`, repair at `41adcb2` after
independent source APPROVE. Task T020 stays BLOCKED on missing live evidence.
