import json
import tempfile
import unittest
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


class VerifyAttemptTest(unittest.TestCase):
    def test_rejects_missing_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'admission.json').write_text(json.dumps(dict(passed=True, checks=dict(ram_min_gib=22))))
            head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
            (base / 'images.json').write_text(json.dumps(dict(head=head)))
            proc = subprocess.run(
                [str(ROOT / '.venv/bin/python'), str(ROOT / 'scripts/t044-probe/verify_attempt.py'), str(base)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn('no attempt', proc.stderr)


if __name__ == '__main__':
    unittest.main()