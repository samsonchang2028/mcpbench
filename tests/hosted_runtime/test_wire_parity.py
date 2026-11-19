"""Same fixed Unicode vectors checked by the independent Go harness."""
import hashlib
import json
from pathlib import Path
import unittest

from contracts.validate import canonical_bytes, canonical_hash, load_bytes


class WireParityIndependent(unittest.TestCase):
    def test_shared_go_python_vectors(self):
        vectors = json.loads((Path(__file__).parents[1]/'openrouter/wire_vectors.json').read_text())
        for vector in vectors:
            with self.subTest(name=vector['name']):
                value = load_bytes(vector['input'].encode())
                expected = vector['canonical'].encode()
                self.assertEqual(canonical_bytes(value), expected)
                self.assertEqual(canonical_hash(value), hashlib.sha256(expected).hexdigest())
