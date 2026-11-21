import hashlib
import unittest
from copy import deepcopy

from contracts import hosted_validate as h
from contracts import validate as c


class HostedV2ContractTests(unittest.TestCase):
    def setUp(self):
        self.manifest = c.load_file(c.ROOT / "manifest.json")["hosted_v2"]
        self.invocation = c.load_file(c.ROOT / "hosted/v2/invocation.example.json")
        self.v1 = c.load_file(c.ROOT / "hosted/v1/invocation.example.json")

    def reject_invocation(self, value):
        with self.assertRaises(c.ContractError):
            h.validate_hosted_invocation(value)

    def test_manifest_and_examples(self):
        self.assertEqual(self.manifest["schema_sha256"], hashlib.sha256((c.ROOT / self.manifest["schema_file"]).read_bytes()).hexdigest())
        self.assertEqual(set(self.manifest["entrypoints"]), h.V2_ENTRYPOINTS)
        registered = {row["file"] for row in self.manifest["examples"]}
        self.assertEqual(registered, {str(p.relative_to(c.ROOT)) for p in (c.ROOT / "hosted/v2").glob("*.example.json")})
        for row in self.manifest["examples"]:
            c.validate(row["contract"], c.load_file(c.ROOT / row["file"]))

    def test_budgets_and_shared_definitions_are_hosted_v1(self):
        v1 = h.SCHEMA["$defs"]
        v2 = h.SCHEMA_V2["$defs"]
        self.assertEqual(set(v2), {"HostedRetrievalPin", "HostedRequestV2", "HostedInvocationV2"})
        self.assertEqual(v2["HostedRequestV2"]["properties"]["budgets"], v1["HostedRequest"]["properties"]["budgets"])
        v1_props = {k for k in v1["HostedRequest"]["properties"]}
        self.assertEqual(set(v2["HostedRequestV2"]["properties"]) - v1_props, {"retrieval"})
        self.assertEqual(set(v2["HostedInvocationV2"]["properties"]), set(v1["HostedInvocation"]["properties"]))
        # The v1 invocation and its frozen full_context label are unchanged.
        h.validate_hosted_invocation(self.v1)
        self.assertEqual(self.v1["request"]["strategy"], "full_context")

    def test_versions_do_not_cross(self):
        crossed = deepcopy(self.v1)
        crossed["request"] = self.invocation["request"]
        self.reject_invocation(crossed)
        crossed = deepcopy(self.invocation)
        crossed["request"] = self.v1["request"]
        self.reject_invocation(crossed)
        for strategy in ("semantic_top_k", "hybrid", "hierarchical"):
            relabelled = deepcopy(self.v1)
            relabelled["request"]["strategy"] = strategy
            self.reject_invocation(relabelled)

    def test_pin_rules(self):
        cases = [
            ("strategy mismatch", {"strategy": "semantic_top_k"}, {}),
            ("k outside grid", {}, {"k": 4}),
            ("ranked without k", {}, {"k": None}),
            ("ranked without index", {}, {"index_sha256": None}),
            ("ranked without embedder", {}, {"embedder_config_sha256": None}),
            ("catalog size", {}, {"catalog_size": 50}),
            ("full context with pins", {"strategy": "full_context"}, {"exposure": "full_context"}),
            ("unknown exposure", {"strategy": "smoke3"}, {"exposure": "smoke3"}),
        ]
        for name, request_change, pin_change in cases:
            with self.subTest(name):
                bad = deepcopy(self.invocation)
                bad["request"].update(request_change)
                bad["request"]["retrieval"].update(pin_change)
                self.reject_invocation(bad)
        full = deepcopy(self.invocation)
        full["request"]["strategy"] = "full_context"
        full["request"]["retrieval"] = {"exposure": "full_context", "catalog_size": 1000, "k": None, "index_sha256": None, "embedder_config_sha256": None}
        h.validate_hosted_invocation(full)

    def test_inherited_invocation_checks_still_apply(self):
        for mutate in (
            lambda v: v["request"]["budgets"].update(model_turns=9),
            lambda v: v["request"].update(grant_id="grant-other"),
            lambda v: v["request"].update(admission_hash="0" * 64),
            lambda v: v["reserved_grant"].update(state="settled"),
            lambda v: v.update(extra=True),
            lambda v: v["request"]["retrieval"].update(extra=True),
        ):
            bad = deepcopy(self.invocation)
            mutate(bad)
            self.reject_invocation(bad)


if __name__ == "__main__":
    unittest.main()
