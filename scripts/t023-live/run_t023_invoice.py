#!/usr/bin/env python3
"""T023 live hosted draft invoice (smoke-invoice). Requires T022 gate + credits."""
import sys
from pathlib import Path

PROBE = Path(__file__).resolve().parents[1] / 't044-probe'
sys.path.insert(0, str(PROBE))
from hosted_runner import HostedRunConfig, run

ROOT = Path(__file__).resolve().parents[2]
CFG = HostedRunConfig(
    out_dir=ROOT / 'artifacts/admission/t023-live-latest',
    image_tag='paid-live',
    task_id='smoke-invoice',
    admit_scope='T023 live smoke-invoice; draft 25000 cents',
    private_dir_prefix='t023-live',
    budgets=dict(context_tokens=8192, completion_tokens=1024, reasoning_effort='low', temperature=0,
                 model_requests=8, tool_calls=12, transient_retries=1, model_timeout_ms=120000,
                 task_timeout_ms=300000),  # frozen HostedConfig consts (contracts/hosted/v1)
)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'run'
    raise SystemExit(run(CFG, mode))


if __name__ == '__main__':
    main()