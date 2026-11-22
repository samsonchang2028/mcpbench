"""Offline tests: errors must raise BudgetUnavailable, never read as $0."""
import json
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget  # noqa: E402

CREDITS = {'data': {'total_credits': 10, 'total_usage': 0.1990765}}
KEY = {'data': {'limit': 5, 'limit_remaining': 5, 'usage': 0}}


def fake(responses):
    def fetch(path, key):
        status, body = responses[path]
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()
    return fetch


class BudgetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.key = Path(tmp.name) / 'key'
        self.key.write_bytes(b'sk-or-fictional-test-key\n')

    def snap(self, credits=(200, CREDITS), key=(200, KEY)):
        return budget.snapshot(self.key, fetch=fake({'/api/v1/credits': credits, '/api/v1/key': key}))

    def test_exact_decimals_and_min_bound(self):
        s = self.snap()
        self.assertEqual(s['account_remaining'], Decimal('9.8009235'))
        self.assertEqual(s['effective_remaining_usd'], Decimal('5'))
        self.assertEqual(budget.printable(s)['account_remaining'], '9.8009235')

    def test_null_key_limit_falls_back_to_account_and_project_cap(self):
        s = self.snap(key=(200, {'data': {'limit': None, 'limit_remaining': None}}))
        self.assertEqual(s['effective_remaining_usd'], Decimal('9.8009235'))
        s = self.snap(credits=(200, {'data': {'total_credits': 50, 'total_usage': 0}}),
                      key=(200, {'data': {'limit': None}}))
        self.assertEqual(s['effective_remaining_usd'], Decimal('10'))

    def test_errors_raise_instead_of_zero(self):
        cases = {
            'http_401': dict(credits=(401, {'error': {'message': 'No auth credentials found'}})),
            'http_403_key': dict(key=(403, {'error': {'message': 'forbidden'}})),
            'http_500_html': dict(credits=(500, b'<html>oops</html>')),
            'non_json_200': dict(credits=(200, b'not json')),
            'no_data': dict(credits=(200, {'error': None})),
            'missing_field': dict(credits=(200, {'data': {'total_credits': 10}})),
            'negative': dict(credits=(200, {'data': {'total_credits': -1, 'total_usage': 0}})),
            'string_amount': dict(credits=(200, {'data': {'total_credits': '10', 'total_usage': 0}})),
            'limit_without_remaining': dict(key=(200, {'data': {'limit': 5}})),
        }
        for name, kwargs in cases.items():
            with self.subTest(name), self.assertRaises(budget.BudgetUnavailable):
                self.snap(**kwargs)

    def test_error_text_never_contains_key(self):
        with self.assertRaises(budget.BudgetUnavailable) as ctx:
            self.snap(credits=(401, {'error': {'message': 'bad'}}))
        self.assertNotIn('fictional-test-key', str(ctx.exception))

    def test_empty_key_file(self):
        self.key.write_bytes(b'\n')
        with self.assertRaises(budget.BudgetUnavailable):
            self.snap()


if __name__ == '__main__':
    unittest.main()
