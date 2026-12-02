#!/usr/bin/env python3
"""One-time provisioning of the ledger for OpenRouter key 2 (BUG-083, T051 Deviation 3).

Creates hosted_runner.SHARED_LEDGER as a new, empty ledger under KEY_REF and carries
the retired ledger's endpoint pins forward, so the same pinned provider endpoint
stays in force. Refuses to touch an existing ledger; never opens or changes the
retired one beyond reading its pin files.

usage: provision_ledger_k2.py
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts/t044-probe'))
from hosted_runner import KEY_REF, RETIRED_LEDGERS, SHARED_LEDGER  # noqa: E402
from launcher.hosted_ledger import HostedLedger  # noqa: E402


def main():
    if SHARED_LEDGER.exists():
        raise SystemExit(f'{SHARED_LEDGER} already exists; refusing to reprovision')
    SHARED_LEDGER.mkdir(mode=0o700)
    try:
        with HostedLedger.create(SHARED_LEDGER, key_ref=KEY_REF) as ledger:
            snap = ledger.snapshot()
    except BaseException:
        shutil.rmtree(SHARED_LEDGER)  # only the directory created above
        raise
    pins = []
    for retired in RETIRED_LEDGERS:
        for pin in sorted(retired.glob('endpoint-pin*.json')):
            if pin.is_symlink() or not pin.is_file():
                raise SystemExit(f'refusing non-regular pin file {pin.name}')
            target = SHARED_LEDGER / pin.name
            if not target.exists():
                shutil.copyfile(pin, target, follow_symlinks=False)
                target.chmod(0o600)
                pins.append(pin.name)
    print(dict(ledger=str(SHARED_LEDGER.relative_to(ROOT)), key_ref=KEY_REF, sequence=snap['sequence'],
               grants=len(snap['grants']), pins=pins))


if __name__ == '__main__':
    main()
