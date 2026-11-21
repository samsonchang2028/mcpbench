#!/usr/bin/env python3
"""T044 bounded live probe (baseline-project, read-only). Requires OpenRouter credits."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hosted_runner import HostedRunConfig, run

ROOT = Path(__file__).resolve().parents[2]
CFG = HostedRunConfig(
    out_dir=ROOT / 'artifacts/admission/t044-probe-latest',
    image_tag='t044-probe',
    task_id='baseline-project',
    admit_scope='T044 live probe; baseline-project read-only',
    private_dir_prefix='t044-probe',
    budgets=dict(context_tokens=8192, completion_tokens=1024, reasoning_effort='low', temperature=0,
                 model_requests=8, tool_calls=12, transient_retries=1, model_timeout_ms=120000,
                 task_timeout_ms=300000),
)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'run'
    raise SystemExit(run(CFG, mode))


if __name__ == '__main__':
    main()