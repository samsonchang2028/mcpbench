"""Offline production embedder build step (mcpbench-embedder-v1).

Reads an embedding-inputs file written by ``catalog-build embed-inputs`` (tool
documents and development task prompts, produced by Go so text rules are never
re-implemented here), embeds every text with the pinned
sentence-transformers/all-MiniLM-L6-v2 ONNX model and writes a canonical
vectors file keyed by sha256(UTF-8 text) with a content_sha256 self-digest.

The pinned configuration is ``internal/retrieval/embed/production.json``; its
canonical hash must equal PINNED_CONFIG_SHA256. Every model file is checked
against the pinned size and SHA-256 before it is loaded, and the bytes that were
hashed are the bytes loaded. No network access: nothing is downloaded and
outbound sockets are refused while the build runs.

    .venv/bin/python -m tools.embedder.build --inputs INPUTS.json --out VECTORS.json \
        [--model-dir ~/.cache/mcpbench/models/all-MiniLM-L6-v2/<revision>]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import platform
import socket
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PRODUCTION_JSON = ROOT / "internal" / "retrieval" / "embed" / "production.json"
PINNED_CONFIG_SHA256 = "bfefeccb7abaadf81c859321491b344c269e3739f62abfe400481a2fc5afaba5"
INPUTS_FORMAT = "mcpbench-embedding-inputs-v1"
VECTORS_FORMAT = "mcpbench-embedding-vectors-v1"
MAX_INPUTS_BYTES = 64 << 20


class EmbedderError(Exception):
    """A refused build: pin, runtime, model file or input mismatch."""


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_pinned(path: Path = PRODUCTION_JSON) -> tuple[dict, dict]:
    doc = json.loads(path.read_bytes())
    if set(doc) != {"config", "identity"}:
        raise EmbedderError("production.json must hold exactly config and identity")
    config, identity = doc["config"], doc["identity"]
    digest = sha256_hex(canonical(config))
    if digest != PINNED_CONFIG_SHA256 or identity.get("config_sha256") != PINNED_CONFIG_SHA256:
        raise EmbedderError(f"pinned config hash mismatch: computed {digest}, identity {identity.get('config_sha256')}")
    expected = {"model_id": config["model_id"], "version": config["revision"], "dimension": config["dimension"],
                "normalization": config["normalization"], "config_sha256": PINNED_CONFIG_SHA256}
    if identity != expected:
        raise EmbedderError("production.json identity does not match its config")
    return config, identity


def check_runtime(config: dict) -> None:
    import numpy
    import onnxruntime
    import tokenizers

    rt = config["runtime"]
    observed = {"python": platform.python_version(), "numpy": numpy.__version__,
                "onnxruntime": onnxruntime.__version__, "tokenizers": tokenizers.__version__}
    for name, version in observed.items():
        if rt[name] != version:
            raise EmbedderError(f"runtime {name} {version} != pinned {rt[name]}")


def read_model_files(model_dir: Path, config: dict) -> dict[str, bytes]:
    """Read every pinned file once and verify size and SHA-256 before use."""
    out = {}
    for rel, pin in sorted(config["files"].items()):
        path = model_dir / rel
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise EmbedderError(f"model file {rel} unreadable: {exc}") from None
        if len(data) != pin["bytes"] or sha256_hex(data) != pin["sha256"]:
            raise EmbedderError(f"model file {rel} does not match pinned size/sha256 (got {len(data)} bytes, "
                                f"sha256 {sha256_hex(data)}); refusing to load")
        out[rel] = data
    return out


# Published docs/benchmark/PREREGISTRATION.md (T039 Addendum A) or None: held-out
# queries are embedded only when every held-out task file is registered there.
HELD_OUT_AFTER: Path | None = None


def _check_held_out_gate(doc: dict) -> None:
    if HELD_OUT_AFTER is None:
        raise EmbedderError("held-out queries need --held-out-after PREREGISTRATION.md")
    if doc.get("splits_included") != ["development", "held_out"]:
        raise EmbedderError("held-out inputs must declare splits development + held_out")
    prereg = HELD_OUT_AFTER.read_text(encoding="utf-8")
    held = 0
    for entry in doc.get("task_files") or []:
        raw = Path(entry["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise EmbedderError("task file changed since inputs were generated")
        if json.loads(raw).get("split") == "held_out":
            held += 1
            if entry["sha256"] not in prereg:
                raise EmbedderError("held-out task file not registered in the preregistration")
    if held == 0:
        raise EmbedderError("held_out_included without any held-out task file")


def read_inputs(path: Path, identity: dict) -> tuple[bytes, list[dict], list[dict]]:
    raw = path.read_bytes()
    if len(raw) > MAX_INPUTS_BYTES:
        raise EmbedderError("inputs file too large")
    doc = json.loads(raw)
    if doc.get("format") != INPUTS_FORMAT:
        raise EmbedderError(f"inputs format {doc.get('format')!r} != {INPUTS_FORMAT}")
    if doc.get("held_out_included") is True:
        _check_held_out_gate(doc)
    elif doc.get("held_out_included") is not False or doc.get("splits_included") != ["development"]:
        raise EmbedderError("inputs must contain development-split queries only (held_out_included false)")
    if doc.get("embedder") != identity:
        raise EmbedderError("inputs were generated for another embedder identity")
    documents, queries = doc.get("documents"), doc.get("queries")
    if not isinstance(documents, list) or not isinstance(queries, list) or not documents or not queries:
        raise EmbedderError("inputs need non-empty documents and queries")
    for role, entries in (("document", documents), ("query", queries)):
        keys = [e.get("sha256") for e in entries]
        if len(set(keys)) != len(keys):
            raise EmbedderError(f"duplicate {role} text")
        for e in entries:
            text = e.get("text")
            if not isinstance(text, str) or not text.strip() or sha256_hex(text.encode("utf-8")) != e.get("sha256"):
                raise EmbedderError(f"{role} sha256 does not match its text")
    return raw, documents, queries


class Model:
    """The pinned tokenizer + ONNX session; one text per session run, no padding."""

    def __init__(self, files: dict[str, bytes], config: dict):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np, self.config = np, config
        self.max_len = int(config["max_seq_length"])
        self.tok = Tokenizer.from_str(files["tokenizer.json"].decode("utf-8"))
        self.tok.enable_truncation(max_length=self.max_len, stride=0, strategy="longest_first", direction="right")
        self.tok.no_padding()
        rt = config["runtime"]
        so = ort.SessionOptions()
        so.intra_op_num_threads = rt["intra_op_num_threads"]
        so.inter_op_num_threads = rt["inter_op_num_threads"]
        so.execution_mode = getattr(ort.ExecutionMode, rt["execution_mode"])
        so.graph_optimization_level = getattr(ort.GraphOptimizationLevel, rt["graph_optimization_level"])
        so.use_deterministic_compute = rt["use_deterministic_compute"]
        so.log_severity_level = 3
        self.sess = ort.InferenceSession(files[config["onnx_file"]], sess_options=so,
                                         providers=[rt["execution_provider"]])
        if self.sess.get_providers() != [rt["execution_provider"]]:
            raise EmbedderError(f"execution providers {self.sess.get_providers()}")
        if [i.name for i in self.sess.get_inputs()] != config["onnx_inputs"] or \
                [o.name for o in self.sess.get_outputs()][0] != config["onnx_output"]:
            raise EmbedderError("ONNX graph inputs/outputs differ from the pinned config")
        self.dim = int(config["dimension"])

    def embed(self, text: str):
        np = self.np
        enc = self.tok.encode(text, add_special_tokens=True)
        if not 0 < len(enc.ids) <= self.max_len:
            raise EmbedderError("tokenized length out of range")
        feeds = {"input_ids": np.asarray([enc.ids], dtype=np.int64),
                 "attention_mask": np.asarray([enc.attention_mask], dtype=np.int64),
                 "token_type_ids": np.asarray([enc.type_ids], dtype=np.int64)}
        (hidden,) = self.sess.run([self.config["onnx_output"]], feeds)
        hidden = np.asarray(hidden[0], dtype=np.float64)
        if hidden.shape != (len(enc.ids), self.dim):
            raise EmbedderError(f"unexpected output shape {hidden.shape}")
        mask = np.asarray(enc.attention_mask, dtype=np.float64)
        pooled = (hidden * mask[:, None]).sum(axis=0) / max(float(mask.sum()), 1e-9)
        norm = float(np.sqrt(np.dot(pooled, pooled)))
        vec = pooled / max(norm, 1e-12)
        if not np.all(np.isfinite(vec)):
            raise EmbedderError("non-finite vector")
        return vec


def encode_vector(vec) -> str:
    import numpy as np
    return base64.b64encode(np.asarray(vec, dtype="<f8").tobytes()).decode("ascii")


def build(inputs_path: Path, model_dir: Path) -> tuple[bytes, dict]:
    config, identity = load_pinned()
    check_runtime(config)
    inputs_raw, documents, queries = read_inputs(inputs_path, identity)
    files = read_model_files(model_dir, config)
    model = Model(files, config)
    out = {"documents": {}, "format": VECTORS_FORMAT, "identity": identity,
           "inputs_sha256": sha256_hex(inputs_raw), "queries": {}}
    for role, entries in (("documents", documents), ("queries", queries)):
        for e in sorted(entries, key=lambda e: e["sha256"]):
            out[role][e["sha256"]] = encode_vector(model.embed(e["text"]))
    out["content_sha256"] = sha256_hex(canonical({"documents": out["documents"], "queries": out["queries"]}))
    data = canonical(out) + b"\n"
    return data, {"documents": len(documents), "queries": len(queries), "inputs_sha256": out["inputs_sha256"],
                  "vectors_sha256": sha256_hex(data), "bytes": len(data)}


def write_atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".embedder-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class _NoNetwork:
    """Refuse outbound connections while the build runs."""

    def __enter__(self):
        self._orig = socket.socket.connect, socket.socket.connect_ex, socket.create_connection

        def deny(*_a, **_k):
            raise EmbedderError("network access refused during the offline embedder build")

        socket.socket.connect = deny
        socket.socket.connect_ex = deny
        socket.create_connection = deny
        return self

    def __exit__(self, *exc):
        socket.socket.connect, socket.socket.connect_ex, socket.create_connection = self._orig
        return False


def default_model_dir() -> Path:
    config, _ = load_pinned()
    return Path.home() / ".cache" / "mcpbench" / "models" / "all-MiniLM-L6-v2" / config["revision"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inputs", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--model-dir", type=Path, default=None)
    ap.add_argument("--held-out-after", type=Path, default=None,
                    help="published PREREGISTRATION.md; admits held-out queries it registers by task file sha256")
    args = ap.parse_args(argv)
    global HELD_OUT_AFTER
    HELD_OUT_AFTER = args.held_out_after
    try:
        with _NoNetwork():
            data, summary = build(args.inputs, args.model_dir or default_model_dir())
            write_atomic(args.out, data)
    except EmbedderError as exc:
        print(f"embedder: refused: {exc}", file=sys.stderr)
        return 1
    print(f"vectors {args.out} sha256={summary['vectors_sha256']} bytes={summary['bytes']} "
          f"documents={summary['documents']} queries={summary['queries']} inputs_sha256={summary['inputs_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
