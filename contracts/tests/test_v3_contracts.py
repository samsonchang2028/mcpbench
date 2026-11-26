import hashlib
import unittest
from copy import deepcopy

from contracts import validate as c


def tool(n):
    return f"scaled_tool_{n:04d}"


class V3ContractTests(unittest.TestCase):
    def setUp(self):
        self.manifest = c.load_file(c.ROOT / "manifest.json")["v3"]

    def example(self, name):
        return c.load_file(c.ROOT / "v3" / f"{name}.json")

    def reject(self, name, value):
        with self.assertRaises(c.ContractError):
            c.validate(name, value)

    def event(self, kind):
        return self.example(f"event-retrieval-{kind}.example")

    def test_manifest_hashes_and_registered_examples(self):
        for file_key, hash_key in [("schema_file", "schema_sha256"), ("strategy_budgets_file", "strategy_budgets_sha256")]:
            self.assertEqual(self.manifest[hash_key], hashlib.sha256((c.ROOT / self.manifest[file_key]).read_bytes()).hexdigest())
        registered = {row["file"] for row in self.manifest["examples"]}
        self.assertEqual(registered, {str(p.relative_to(c.ROOT)) for p in (c.ROOT / "v3").glob("*.json") if p.name != "schema.json"})
        for row in self.manifest["examples"]:
            with self.subTest(file=row["file"]):
                c.validate(row["contract"], c.load_file(c.ROOT / row["file"]))

    def test_versions_do_not_cross(self):
        v1 = c.load_file(c.ROOT / "v1/agent-request.example.json")
        c.validate("AgentRequest", v1)
        self.reject("AgentRequest", {**v1, "retrieval": self.example("agent-request.example")["retrieval"]})
        q = self.example("agent-request.example")
        self.reject("AgentRequest", {k: v for k, v in q.items() if k != "retrieval"})
        event = self.event("semantic")
        self.reject("Event", {**event, "schema_version": 2})
        del event["stream_id"]
        self.reject("Event", event)

    def test_native_request_rules(self):
        q = self.example("agent-request.example")
        for change in [{"strategy": "hybrid"}, {"strategy": "full_context"}]:
            self.reject("AgentRequest", {**q, **change})
        full = deepcopy(q)
        full["strategy"] = "full_context"
        full["retrieval"].update(exposure="full_context", k=None, index_sha256=None, embedder_config_sha256=None)
        self.reject("AgentRequest", full)
        for change in [{"k": 4}, {"k": None}, {"index_sha256": None}, {"embedder_config_sha256": None}, {"catalog_size": 50}]:
            bad = deepcopy(q)
            bad["retrieval"].update(change)
            self.reject("AgentRequest", bad)

    def mutate(self, kind, fn):
        event = self.event(kind)
        fn(event["data"])
        self.reject("Event", event)

    def test_full_context_untruncated_ordered_unscored(self):
        def truncate(d):
            d["selected"].pop()
            d["exposed_tool_ids"].pop()
        def reorder(d):
            d["selected"].reverse()
            d["exposed_tool_ids"].reverse()
        def score(d):
            d["selected"][0]["score"] = 0.5
        def pinned(d):
            d["k"] = 5
        def embedding(d):
            d["cost"]["embedding_calls"] = 1
        def routing(d):
            d["cost"]["model_calls"] = 1
        for fn in (truncate, reorder, score, pinned, embedding, routing):
            with self.subTest(fn.__name__):
                self.mutate("full-context", fn)

    def test_ranked_selection_rules(self):
        def unauthorized(d):
            d["selected"][0]["tool_id"] = d["exposed_tool_ids"][0] = "billing_send_invoice"
        def over_k(d):
            d["k"] = 3
        def tie_order(d):
            d["selected"][1]["score"], d["selected"][2]["score"] = 0.40, 0.42
        def selected_mismatch(d):
            d["exposed_tool_ids"][0], d["exposed_tool_ids"][1] = d["exposed_tool_ids"][1], d["exposed_tool_ids"][0]
        def no_index(d):
            d["index_sha256"] = None
        def dev_as_finding(d):
            d["semantic_findings"] = True
        def dev_unlabelled(d):
            d["embedder"]["development_only"] = False
        def label_hash(d):
            d["embedder"]["config_sha256"] = "5" * 64
        def routing_cost(d):
            d["cost"]["routing_prompt_tokens"] = 3
        def strategy_mismatch(d):
            d["strategy"] = "hybrid"
        def over_catalog(d):
            d["denied_count"] = 1
        def unsorted_candidates(d):
            d["authorized_tool_ids"].reverse()
        for fn in (unauthorized, over_k, tie_order, selected_mismatch, no_index, dev_as_finding, dev_unlabelled,
                   label_hash, routing_cost, strategy_mismatch, over_catalog, unsorted_candidates):
            with self.subTest(fn.__name__):
                self.mutate("semantic", fn)

    def test_hybrid_detail_rules(self):
        def not_prefix(d):
            cands = d["detail"]["hybrid"]["candidates"]
            cands[0]["tool_id"], cands[5]["tool_id"] = cands[5]["tool_id"], cands[0]["tool_id"]
        def keyword_len(d):
            d["detail"]["hybrid"]["keyword_list_len"] += 1
        def missing_vector(d):
            d["detail"]["hybrid"]["candidates"][0]["vector_rank"] = 0
        def fused_ranks(d):
            d["detail"]["hybrid"]["candidates"][0]["fused_rank"] = 2
        def wrong_kind(d):
            d["detail"] = {"kind": "semantic"}
        for fn in (not_prefix, keyword_len, missing_vector, fused_ranks, wrong_kind):
            with self.subTest(fn.__name__):
                self.mutate("hybrid", fn)

    def test_hierarchical_routing_rules(self):
        def outside_domain(d):
            d["selected"][0]["tool_id"] = d["exposed_tool_ids"][0] = "billing_list_items"
            d["selected"][0]["score"] = 0.9
        def not_offered(d):
            d["detail"]["routing"]["chosen_domains"] = ["ledger"]
        def outcome(d):
            d["detail"]["routing"]["outcome"] = "no_authorized_domains"
        def cost_mismatch(d):
            d["cost"]["routing_prompt_tokens"] = 1
        def three_domains(d):
            d["detail"]["routing"]["chosen_domains"] = ["customers", "invoices", "items"]
        for fn in (outside_domain, not_offered, outcome, cost_mismatch, three_domains):
            with self.subTest(fn.__name__):
                self.mutate("hierarchical", fn)

    def test_hierarchical_protocol_v2_domains(self):
        # T049: protocol v2 routes up to three of twenty domains (breadth IDs included).
        e = deepcopy(self.event("hierarchical"))
        d = e["data"]
        d["protocol_id"] = "mcpbench-retrieval-v2"
        d["detail"]["routing"]["offered_domains"] = sorted(d["detail"]["routing"]["offered_domains"] + ["calendar", "support_tickets"])
        d["detail"]["routing"]["chosen_domains"] = ["customers", "invoices", "items"]
        c.validate("Event", e)
        d["detail"]["routing"]["chosen_domains"] = ["calendar", "customers", "invoices", "items"]
        self.reject("Event", e)
        d["detail"]["routing"]["chosen_domains"] = ["customers", "invoices", "items"]
        d["protocol_id"] = "mcpbench-retrieval-v3"
        self.reject("Event", e)

    def test_thousand_tool_full_context_and_bounds(self):
        event = self.event("full-context")
        d = event["data"]
        ids = [tool(n) for n in range(1000)]
        d.update(catalog_size=1000, catalog_hash="6" * 64, authorized_tool_ids=ids, exposed_tool_ids=ids,
                 selected=[{"tool_id": i, "score": 0} for i in ids])
        c.validate("Event", event)
        d["catalog_size"] = 100
        self.reject("Event", event)
        d["catalog_size"] = 1000
        d["denied_count"] = 1
        self.reject("Event", event)
        ids = ids + [tool(1000)]
        d.update(denied_count=0, authorized_tool_ids=ids, exposed_tool_ids=ids, selected=[{"tool_id": i, "score": 0} for i in ids])
        self.reject("Event", event)

    def test_smoke3_only_in_ten_tool_catalog(self):
        event = self.event("full-context")
        d = event["data"]
        smoke = ["billing_list_customers", "billing_list_items", "billing_create_draft_invoice"]
        d.update(exposure="smoke3", authorized_tool_ids=smoke, exposed_tool_ids=smoke, selected=[{"tool_id": i, "score": 0} for i in smoke])
        c.validate("Event", event)
        d["catalog_size"] = 100
        self.reject("Event", event)

    def test_strategy_budgets_restate_frozen_values(self):
        budgets = self.example("strategy-budgets")
        c.validate("StrategyBudgets", budgets)
        hosted, native = budgets["profiles"]
        for profile, change in [(0, {"total_context_tokens": 16384, "input_tokens_upper_bound": 15360}), (0, {"model_requests": 9}),
                                (0, {"excluded": [{"exposure": "full_context", "catalog_size": 1000, "k": None, "reason": "input_exceeds_frozen_context_budget"}]}),
                                (0, {"exposures": ["full_context", "hybrid", "hierarchical"]}), (0, {"comparison_eligible": False}),
                                (1, {"excluded": []}), (1, {"comparison_eligible": True}), (1, {"tool_calls": 13})]:
            with self.subTest(profile=profile, change=change):
                bad = deepcopy(budgets)
                bad["profiles"][profile].update(change)
                self.reject("StrategyBudgets", bad)
        self.reject("StrategyBudgets", {**budgets, "frozen_budgets_changed": True})
        self.reject("StrategyBudgets", {**budgets, "profiles": [hosted, hosted]})

    def test_v3_agent_stream(self):
        event = self.event("semantic")
        c.validate("EventStream", [{**event, "event_id": "agent-1", "sequence": 1}])
        base = ["exposed_tool_ids", "authorized_tool_ids", "catalog_hash", "query_hash", "schema_hash", "duration_ms"]
        v2 = {**event, "schema_version": 2, "event_id": "agent-1", "sequence": 1, "data": {k: event["data"][k] for k in base}}
        c.validate("Event", v2)
        # One producer stream cannot switch event versions.
        self.reject("EventStream", [v2, {**event, "event_id": "agent-2", "sequence": 2}])

    def test_production_embedder_registration(self):
        m = c.load_file(c.ROOT / "manifest.json")["retrieval_embedder_production"]
        raw = (c.ROOT / m["file"]).read_bytes()
        pin = c.load_bytes(raw)
        self.assertEqual(m["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(c.canonical_hash(pin["config"]), pin["identity"]["config_sha256"])
        self.assertEqual(m["config_sha256"], pin["identity"]["config_sha256"])
        go = c.ROOT.parent / "internal/retrieval/embed/production.json"
        self.assertEqual(go.read_bytes(), raw)
        # The frozen protocol is not edited; the pin is registered beside it.
        self.assertEqual(c.load_file(c.ROOT / "retrieval/v1/protocol.json")["embedders"]["production"]["status"], "unresolved")

    def test_production_embedder_label(self):
        pin = c.load_file(c.ROOT / "retrieval/embedder/production-v1.json")["identity"]
        e = self.event("semantic")
        e["data"]["embedder"] = {**pin, "development_only": False}
        e["data"]["embedder_config_sha256"] = pin["config_sha256"]
        e["data"]["semantic_findings"] = True
        c.validate("Event", e)
        for name, edit in {
            "labelled development": lambda d: d["embedder"].update(development_only=True),
            "other revision": lambda d: d["embedder"].update(version="0" * 40),
            "other dimension": lambda d: d["embedder"].update(dimension=768),
            "finding withheld": lambda d: d.update(semantic_findings=False),
        }.items():
            with self.subTest(name=name):
                bad = deepcopy(e)
                edit(bad["data"])
                self.reject("Event", bad)
        unregistered = deepcopy(e)
        unregistered["data"]["embedder"].update(model_id="example/other-model")
        self.reject("Event", unregistered)


if __name__ == "__main__":
    unittest.main()
