import hashlib
import unittest
from copy import deepcopy

from contracts import hosted_runtime_validate as r
from contracts import hosted_validate as h
from contracts import validate as c

INDEX = "838223be20f3af547b181a7e3811f09f4ca37874b9f4c46aec0bd54190f56fe7"


class HostedV3ContractTests(unittest.TestCase):
    def setUp(self):
        self.manifest = c.load_file(c.ROOT / "manifest.json")
        self.v1_launch = c.load_file(c.ROOT / "hosted/v1/launch.example.json")

    def launch(self, strategy):
        value = deepcopy(self.v1_launch)
        ranked = strategy != "full_context"
        value.update(schema_version=2, argv=h.pinned_argv(strategy), strategy=strategy, index_sha256=INDEX if ranked else None)
        if ranked:
            value["mounts"].append(dict(target=h.INDEX_TARGET, source_ref="index-ref", read_only=True, kind="file", uid=1000, gid=1000,
                                        mode=0o600, parent_mode=0o700, symlink=False, link_count=1, size_bytes=62594))
        return value

    def test_manifest_registers_new_versions_and_frozen_bytes_are_unchanged(self):
        for key, entrypoints in (("hosted_v3", h.V3_ENTRYPOINTS), ("hosted_runtime_v2", r.V2_ENTRYPOINTS)):
            with self.subTest(key):
                row = self.manifest[key]
                self.assertEqual(row["schema_sha256"], hashlib.sha256((c.ROOT / row["schema_file"]).read_bytes()).hexdigest())
                self.assertEqual(set(row["entrypoints"]), entrypoints)
        for key in ("hosted_v1", "hosted_v2", "hosted_runtime_v1", "v3"):
            with self.subTest(frozen=key):
                row = self.manifest[key]
                self.assertEqual(row["schema_sha256"], hashlib.sha256((c.ROOT / row["schema_file"]).read_bytes()).hexdigest())
        self.assertEqual(h.ENTRYPOINTS, frozenset(n for n in h.SCHEMA["$defs"] if n.startswith("Hosted")))

    def test_new_objects_extend_hosted_v1_exactly(self):
        v1, v3 = h.SCHEMA["$defs"], h.SCHEMA_V3["$defs"]
        launch, old = v3["HostedLaunchV2"]["properties"], v1["HostedLaunch"]["properties"]
        self.assertEqual(set(launch) - set(old), {"strategy", "index_sha256"})
        for name in set(old) - {"schema_version", "argv", "mounts"}:
            self.assertEqual(launch[name], old[name], name)
        mount, base = deepcopy(v3["PinnedMount"]), deepcopy(v1["Mount"])
        self.assertEqual(mount["properties"].pop("target")["enum"], base["properties"].pop("target")["enum"] + [h.INDEX_TARGET])
        self.assertEqual(mount, base)
        self.assertEqual(set(v3["HostedBundleV2"]["properties"]) - set(v1["HostedBundle"]["properties"]), {"selection_trace"})
        manifest, old = r.SCHEMA_V2["$defs"]["HostedRuntimeManifestV2"]["properties"], r.SCHEMA["$defs"]["HostedRuntimeManifest"]["properties"]
        self.assertEqual(set(manifest) - set(old), {"strategy", "retrieval", "index_file", "reported_run"})
        self.assertEqual(manifest["budgets"], old["budgets"])

    def test_pinned_launch_rules(self):
        for strategy in ("full_context", "semantic_top_k", "hybrid", "hierarchical"):
            with self.subTest(strategy=strategy):
                h.validate("HostedLaunch", self.launch(strategy))
                h.validate("HostedLaunchV2", self.launch(strategy))
        index = lambda v: next(m for m in v["mounts"] if m["target"] == h.INDEX_TARGET)
        cases = [
            ("ranked without index mount", "hybrid", lambda v: v["mounts"].pop()),
            ("full context with index mount", "full_context", lambda v: v["mounts"].append(index(self.launch("hybrid")))),
            ("argv of another strategy", "semantic_top_k", lambda v: v.update(argv=h.pinned_argv("hybrid"))),
            ("v1 argv at v2", "full_context", lambda v: v.update(argv=h.BASE_ARGV)),
            ("ranked without index pin", "hierarchical", lambda v: v.update(index_sha256=None)),
            ("full context with index pin", "full_context", lambda v: v.update(index_sha256=INDEX)),
            ("writable index", "hybrid", lambda v: index(v).update(read_only=False)),
            ("index mode", "hybrid", lambda v: index(v).update(mode=0o644)),
            ("index parent", "hybrid", lambda v: index(v).update(parent_mode=0o755)),
            ("empty index", "hybrid", lambda v: index(v).update(size_bytes=0)),
            ("index directory", "hybrid", lambda v: index(v).update(kind="directory")),
            ("index reuses source", "hybrid", lambda v: index(v).update(source_ref=v["mounts"][0]["source_ref"])),
            ("unknown strategy", "full_context", lambda v: v.update(strategy="smoke3")),
        ]
        for name, strategy, mutate in cases:
            with self.subTest(name):
                bad = self.launch(strategy)
                mutate(bad)
                with self.assertRaises(c.ContractError):
                    h.validate("HostedLaunch", bad)
        # hosted/v1 launch semantics are unchanged: it never carries an index mount.
        h.validate("HostedLaunch", self.v1_launch)
        v1_index = deepcopy(self.v1_launch)
        v1_index["mounts"].append(index(self.launch("hybrid")))
        with self.assertRaises(c.ContractError):
            h.validate("HostedLaunch", v1_index)

    def test_runtime_manifest_v2_binds_strategy(self):
        manifest = dict(schema_version=2, kind="mcpbench.hosted-runtime-manifest", run_id="run-1", attempt_id="attempt-1",
                        source_task_hash="1" * 64, runtime_task_hash="2" * 64, fixture_hash="3" * 64, evaluator_config_hash="4" * 64,
                        hosted_config_hash="5" * 64, invocation_hash="6" * 64,
                        budgets=c.load_file(c.ROOT / "hosted/v2/request.example.json")["budgets"],
                        strategy="hybrid", retrieval=dict(exposure="hybrid", catalog_size=10, k=5, index_sha256=INDEX, embedder_config_sha256="7" * 64),
                        index_file="catalog/v1/ten-tool.prod-index.json", reported_run=True)
        r.validate("HostedRuntimeManifestV2", manifest)
        for name, change in [("strategy differs", {"strategy": "semantic_top_k"}), ("index file without pin", {"strategy": "full_context",
                             "retrieval": dict(exposure="full_context", catalog_size=10, k=None, index_sha256=None, embedder_config_sha256=None)}),
                             ("index outside catalog", {"index_file": "../secret-index.json"}), ("v1 version", {"schema_version": 1}),
                             ("hash domains confused", {"evaluator_config_hash": "5" * 64})]:
            with self.subTest(name):
                with self.assertRaises(c.ContractError):
                    r.validate("HostedRuntimeManifestV2", dict(manifest, **change))


if __name__ == "__main__":
    unittest.main()
