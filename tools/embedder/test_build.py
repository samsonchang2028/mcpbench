"""Tests for the offline embedder build step. Run with the EMB venv:

    .venv/bin/python -m unittest tools.embedder.test_build

Tests that need the pinned model files or the uv `embed` dependency group skip
(reported as skipped, not passed) when they are absent.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.embedder import build as b

CONFIG, IDENTITY = b.load_pinned()
MODEL_DIR = b.default_model_dir()
HAVE_MODEL = (MODEL_DIR / CONFIG["onnx_file"]).is_file()
try:
    import numpy  # noqa: F401
    import onnxruntime  # noqa: F401
    HAVE_EMBED_GROUP = True
except ImportError:
    HAVE_EMBED_GROUP = False
NEEDS_EMBED_GROUP = "uv dependency group 'embed' not installed in this interpreter (UNRUN)"


def entry(text: str, **extra) -> dict:
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text, **extra}


def inputs_doc(**over) -> dict:
    doc = {
        "catalog": {"catalog_hash": "0" * 64, "catalog_id": "t", "catalog_version": "1", "snapshot_sha256": "0" * 64,
                    "tool_count": 2},
        "document_rule": "retrieval.ToolDocument exactly, UTF-8, no prefix",
        "documents": [entry("billing_create_draft_invoice\ninvoices\nCreate a fictional draft invoice; never send or pay.\n"
                            "customer_id due_date invoice_date lines", tool_id="billing_create_draft_invoice"),
                      entry("billing_get_project\nprojects\nGet one fictional project.\nproject_id",
                            tool_id="billing_get_project")],
        "embedder": IDENTITY, "excluded_tasks": [], "format": b.INPUTS_FORMAT, "held_out_included": False,
        "queries": [entry("Create a draft invoice for customer CUST-001.", task_ids=["x"])],
        "query_rule": "AgentRequest.prompt", "splits_included": ["development"], "task_files": [],
    }
    doc.update(over)
    return doc


class PinTests(unittest.TestCase):
    def test_pinned_config_matches_go_embedded_file(self):
        self.assertEqual(b.sha256_hex(b.canonical(CONFIG)), b.PINNED_CONFIG_SHA256)
        self.assertEqual(IDENTITY["config_sha256"], b.PINNED_CONFIG_SHA256)
        self.assertEqual(IDENTITY["model_id"], "sentence-transformers/all-MiniLM-L6-v2")
        self.assertEqual(IDENTITY["version"], "1110a243fdf4706b3f48f1d95db1a4f5529b4d41")
        self.assertEqual((IDENTITY["dimension"], IDENTITY["normalization"]), (384, "l2"))
        rt = CONFIG["runtime"]
        self.assertEqual((rt["intra_op_num_threads"], rt["inter_op_num_threads"], rt["execution_mode"]),
                         (1, 1, "ORT_SEQUENTIAL"))
        self.assertEqual(CONFIG["max_seq_length"], 256)

    def test_edited_pin_refused(self):
        with tempfile.TemporaryDirectory() as d:
            doc = json.loads(b.PRODUCTION_JSON.read_bytes())
            doc["config"]["max_seq_length"] = 128
            p = Path(d) / "p.json"
            p.write_text(json.dumps(doc))
            with self.assertRaises(b.EmbedderError):
                b.load_pinned(p)

    @unittest.skipUnless(HAVE_EMBED_GROUP, NEEDS_EMBED_GROUP)
    def test_runtime_versions_pinned(self):
        b.check_runtime(CONFIG)
        bad = json.loads(json.dumps(CONFIG))
        bad["runtime"]["onnxruntime"] = "0.0.0"
        with self.assertRaises(b.EmbedderError):
            b.check_runtime(bad)

    def test_no_network_client_code(self):
        src = Path(b.__file__).read_text()
        for banned in ("huggingface_hub", "urllib", "requests", "http.client", "hf_hub_download"):
            self.assertNotIn(banned, src)
        with b._NoNetwork():
            with self.assertRaises(b.EmbedderError):
                socket.create_connection(("127.0.0.1", 9))
        self.assertIsNot(socket.create_connection, None)


class InputTests(unittest.TestCase):
    def check_refused(self, doc: dict):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "in.json"
            p.write_bytes(b.canonical(doc))
            with self.assertRaises(b.EmbedderError):
                b.read_inputs(p, IDENTITY)

    def test_valid(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "in.json"
            p.write_bytes(b.canonical(inputs_doc()))
            raw, docs, qs = b.read_inputs(p, IDENTITY)
            self.assertEqual((len(docs), len(qs)), (2, 1))

    def test_refusals(self):
        bad_hash = inputs_doc()
        bad_hash["queries"][0]["sha256"] = "0" * 64
        dup = inputs_doc()
        dup["documents"].append(dup["documents"][0])
        for doc in (inputs_doc(held_out_included=True), inputs_doc(splits_included=["development", "held_out"]),
                    inputs_doc(format="other"), inputs_doc(embedder={**IDENTITY, "dimension": 768}),
                    inputs_doc(queries=[]), bad_hash, dup):
            self.check_refused(doc)


@unittest.skipUnless(HAVE_MODEL, f"pinned model cache absent at {MODEL_DIR} (UNRUN)")
@unittest.skipUnless(HAVE_EMBED_GROUP, NEEDS_EMBED_GROUP)
class ModelTests(unittest.TestCase):
    def linked_copy(self, d: Path) -> Path:
        dst = d / "model"
        for rel in CONFIG["files"]:
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(MODEL_DIR / rel, dst / rel)
        return dst

    def test_file_hash_mismatch_refused_before_loading(self):
        with tempfile.TemporaryDirectory() as d:
            m = self.linked_copy(Path(d))
            (m / "tokenizer.json").unlink()
            data = bytearray((MODEL_DIR / "tokenizer.json").read_bytes())
            data[100] ^= 1
            (m / "tokenizer.json").write_bytes(bytes(data))
            inp = Path(d) / "in.json"
            inp.write_bytes(b.canonical(inputs_doc()))
            with mock.patch("onnxruntime.InferenceSession", side_effect=AssertionError("loaded")):
                with self.assertRaisesRegex(b.EmbedderError, "tokenizer.json"):
                    b.build(inp, m)
                (m / "modules.json").unlink()
                with self.assertRaisesRegex(b.EmbedderError, "modules.json"):
                    b.build(inp, m)

    def test_two_runs_byte_identical(self):
        with tempfile.TemporaryDirectory() as d:
            inp = Path(d) / "in.json"
            inp.write_bytes(b.canonical(inputs_doc()))
            outs = []
            for i in range(2):  # separate processes: fresh sessions
                out = Path(d) / f"v{i}.json"
                r = subprocess.run([sys.executable, "-m", "tools.embedder.build", "--inputs", str(inp), "--out", str(out)],
                                   cwd=b.ROOT, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                outs.append(out.read_bytes())
            self.assertEqual(outs[0], outs[1])
            raw = outs[0]
            self.assertEqual(raw, b.canonical(json.loads(raw)) + b"\n")
            v = json.loads(raw)
            self.assertEqual(v["identity"], IDENTITY)
            self.assertEqual(v["content_sha256"], hashlib.sha256(
                b.canonical({"documents": v["documents"], "queries": v["queries"]})).hexdigest())
            self.assertEqual(v["inputs_sha256"], hashlib.sha256(inp.read_bytes()).hexdigest())
            import numpy as np
            vecs = {k: np.frombuffer(base64.b64decode(s), dtype="<f8") for part in ("documents", "queries")
                    for k, s in v[part].items()}
            self.assertEqual(len(vecs), 3)
            for vec in vecs.values():
                self.assertEqual(vec.shape, (384,))
                self.assertAlmostEqual(float(np.dot(vec, vec)), 1.0, places=12)
            q = vecs[inputs_doc()["queries"][0]["sha256"]]
            inv, proj = (vecs[e["sha256"]] for e in inputs_doc()["documents"])
            self.assertGreater(float(q @ inv), float(q @ proj))

    def test_truncation_at_256_tokens(self):
        model = b.Model(b.read_model_files(MODEL_DIR, CONFIG), CONFIG)
        long = " ".join(["invoice"] * 600)
        self.assertEqual(len(model.tok.encode(long).ids), 256)
        self.assertEqual(model.embed(long).shape, (384,))


if __name__ == "__main__":
    unittest.main()


class HeldOutGateTest(unittest.TestCase):
    def test_gate(self):
        import hashlib, json, tempfile
        from pathlib import Path
        from tools.embedder import build as b
        with tempfile.TemporaryDirectory() as d:
            task = Path(d) / 'held.json'
            task.write_bytes(json.dumps({'split': 'held_out'}).encode())
            sha = hashlib.sha256(task.read_bytes()).hexdigest()
            doc = {'held_out_included': True, 'splits_included': ['development', 'held_out'],
                   'task_files': [{'file': str(task), 'sha256': sha}]}
            prereg = Path(d) / 'prereg.md'
            try:
                b.HELD_OUT_AFTER = None
                with self.assertRaises(b.EmbedderError):
                    b._check_held_out_gate(doc)
                prereg.write_text('nothing registered')
                b.HELD_OUT_AFTER = prereg
                with self.assertRaises(b.EmbedderError):
                    b._check_held_out_gate(doc)
                prereg.write_text(f'| held | `{sha}` |')
                b._check_held_out_gate(doc)
                task.write_bytes(b'{"split":"held_out","x":1}')
                with self.assertRaises(b.EmbedderError):
                    b._check_held_out_gate(doc)
            finally:
                b.HELD_OUT_AFTER = None
