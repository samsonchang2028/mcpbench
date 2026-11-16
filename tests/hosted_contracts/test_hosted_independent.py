"""Independent adversarial fixtures; import contracts from candidate CWD."""

from copy import deepcopy
import datetime as dt
import hashlib
from pathlib import Path
import socket
import unittest
from unittest.mock import patch

from contracts import validate as c


class HostedIndependent(unittest.TestCase):
    def test_historical_contract_and_invoice_bytes_are_frozen(self):
        # Independently captured by root from 7936cc9 before candidate changes.
        hashes = {
            "contracts/v1/schema.json": "12a0353cb97eb1bdfab779de90a98a97b2616ef95d8b16a698c559bf8face223",
            "contracts/v2/event.schema.json": "4c68c938302d91167aad681744faec212ed66db4d89bb7706141fa41cf1bc4f4",
            "contracts/v1/agent-request.example.json": "0718596d8828a8de67fdd91e0ac53adb7807b1a8b451cee2da99f5bd96a8b654",
            "contracts/v1/agent-result.example.json": "801ac8691d721176941ba07138779233c44df83902e79824308cd0dbcf0b288a",
            "contracts/v1/task.example.json": "3a03dea7deb25699031d9747b9e0e0cd6983889510761e577aaa111c8438e727",
            "contracts/v1/fixture.example.json": "6fc9ea5b125bdc0008056272c24beaa5793d8d3890a6f1fc21e8e72b7d79fa81",
            "contracts/v1/event.example.json": "f275875bd00decd495d57dc9a86edc2230e93af6bce7f23c2948070fe7706a7b",
            "contracts/v2/event.example.json": "a49c30baf200d11d85acffe2cbafdbd8946b3100fe6644615279bd2ad39b4e13",
            "internal/agent/schema.json": "12a0353cb97eb1bdfab779de90a98a97b2616ef95d8b16a698c559bf8face223",
            "internal/mcp/schema.json": "12a0353cb97eb1bdfab779de90a98a97b2616ef95d8b16a698c559bf8face223",
        }
        for path, expected in hashes.items():
            with self.subTest(path=path):
                self.assertEqual(hashlib.sha256((Path.cwd() / path).read_bytes()).hexdigest(), expected)

    def fixture(self, name):
        return c.load_file(c.ROOT / "hosted" / "v1" / (name + ".example.json"))

    def reject(self, contract, value):
        with self.assertRaises(c.ContractError):
            c.validate(contract, value)

    def mutants(self, contract, original, fields):
        c.validate(contract, original)
        for field, bad_values in fields.items():
            for value in bad_values:
                with self.subTest(contract=contract, field=field, value=value):
                    changed = deepcopy(original)
                    changed[field] = value
                    self.reject(contract, changed)

    def test_candidate_import_and_examples_are_offline(self):
        self.assertEqual(c.ROOT.resolve(), (Path.cwd() / "contracts").resolve(),
                         "Run from production candidate CWD, not tester worktree")
        with patch.object(socket, "socket", side_effect=AssertionError("network forbidden")):
            for name in ("config", "admission", "launch", "request", "call", "usage", "invocation",
                         "result", "trace", "ledger", "bundle"):
                with self.subTest(name=name):
                    c.validate("Hosted" + name.title(), self.fixture(name))

    def test_config_pins_route_policy_settings_and_budgets(self):
        self.mutants("HostedConfig", self.fixture("config"), {
            "backend": ["ollama", "anthropic"],
            "endpoint": ["http://openrouter.ai/api/v1/chat/completions",
                         "https://openrouter.ai.evil.invalid/api/v1/chat/completions",
                         "https://openrouter.ai/api/v1/chat/completions/"],
            "model_id": ["openai/gpt-oss-120b", "gpt-oss-20b"],
            "context_tokens": [8193, 4096, True, 8192.0],
            "completion_tokens": [1025, 512], "reasoning_effort": ["none", "high"],
            "temperature": [1, False, 0.0], "model_requests": [9],
            "tool_calls": [13], "transient_retries": [2],
            "model_timeout_ms": [120001], "task_timeout_ms": [300001],
            "allow_fallbacks": [True], "require_parameters": [False], "zdr": [False],
            "safety_retention": [True], "data_collection": ["allow"],
            "optional_logging": [True], "byok": [True], "native_tools": [True],
            "redirects": [True], "proxy": [True], "fee_classes_complete": [False],
            "seed": [1], "keep_alive": ["1h"], "think": [False],
        })

    def test_key_policy_and_lifetime_tranche(self):
        self.mutants("HostedAdmission", self.fixture("admission"), {
            "key_limit_nano_usd": [10000000001, -1, 10.0, True],
            "key_effective_remaining_nano_usd": [10000000001, -1],
            "key_limit_reset": ["daily", "monthly", None],
            "dedicated_key": [False], "management_key": [True], "other_consumers": [True],
            "grant_nano_usd": [-1, 10000000001, 0.5],
        })
        self.mutants("HostedLedger", self.fixture("ledger"), {
            "tranche_id": ["new-key-new-budget"], "currency": ["EUR"],
            "unit": ["cents", "USD"], "limit_nano_usd": [10000000001, 10, True],
            "reset": [True],
        })

    def test_secret_delivery_is_narrow(self):
        launch = self.fixture("launch")
        self.mutants("HostedLaunch", launch, {
            "role": ["evaluator", "mcp", "verifier"], "uid": [0], "gid": [0],
            "redaction_registered": [False], "ledger_mount": [True],
            "environment": [{"OPENROUTER_API_KEY": "synthetic-marker-only"},
                            {"HTTPS_PROXY": "https://proxy.invalid"}],
            "argv": [launch["argv"] + " --api-key synthetic-marker-only"],
        })
        key_index = next(i for i, mount in enumerate(launch["mounts"])
                         if mount["target"] == "/run/secrets/openrouter-api-key")
        for field, bad_values in {
            "read_only": [False], "kind": ["directory"], "uid": [0], "gid": [0],
            "mode": [0o600, 0o444, 0o000], "parent_mode": [0o755, 0o777],
            "symlink": [True], "link_count": [2], "size_bytes": [0, 4097],
            "target": ["/run/secrets/auth.json", "/tmp/key"],
        }.items():
            for value in bad_values:
                with self.subTest(field=field, value=value):
                    changed = deepcopy(launch)
                    changed["mounts"][key_index][field] = value
                    self.reject("HostedLaunch", changed)
        changed = deepcopy(launch)
        changed["mounts"].pop(key_index)
        self.reject("HostedLaunch", changed)

    def test_public_invocation_excludes_private_fields_and_legacy_model(self):
        request = self.fixture("request")
        self.mutants("HostedRequest", request, {
            "expected_state": [{}], "oracle": [{}], "api_key": ["synthetic-marker-only"],
            "auth": [{}], "model": ["qwen3.5:9b"], "endpoint": ["https://evil.invalid"],
            "strategy": ["semantic_top_k"],
        })
        for field, value in {"context_tokens": 8193, "output_tokens": 1025,
                             "model_turns": 9, "transient_retries": 2,
                             "verification_calls": 3, "verification_retries": 1}.items():
            changed = deepcopy(request)
            changed["budgets"][field] = value
            self.reject("HostedRequest", changed)

    def test_cost_decimal_and_counts_are_strict(self):
        usage = self.fixture("usage")
        self.mutants("HostedUsage", usage, {
            "cost_decimal_usd": ["NaN", "Infinity", "1e-9", "-0.1", "+0.1", " 0.1",
                                 "00.1", ".1", "1.", 0.1, "0.0000000000000000001"],
            "cost_nano_usd": [-1, True, 1.5, 10000000001],
            "prompt_tokens": [-1, True, 1.0, "1"],
            "completion_tokens": [-1, True, 1.0, "1"],
        })
        for field in ("prompt_tokens", "completion_tokens", "total_tokens", "reasoning_tokens",
                      "cache_read_tokens", "cache_write_tokens", "generation_id", "model_id",
                      "provider_slug", "identity_evidence_hash", "usage_evidence_hash"):
            with self.subTest(missing=field):
                changed = deepcopy(usage)
                changed[field] = None
                self.reject("HostedUsage", changed)
        for field in ("reasoning_tokens", "cache_read_tokens", "cache_write_tokens"):
            changed = deepcopy(usage)
            changed[field] = 10000000
            self.reject("HostedUsage", changed)
        changed = deepcopy(usage)
        changed["total_tokens"] += 1
        self.reject("HostedUsage", changed)
        changed = deepcopy(usage)
        changed["cost_decimal_usd"] = "0.0000000001"
        changed["cost_nano_usd"] = 1
        c.validate("HostedUsage", changed)
        changed["cost_nano_usd"] = 0
        self.reject("HostedUsage", changed)

    def test_evidence_ttl_inclusive_boundaries_and_future_rejection(self):
        admission = self.fixture("admission")
        admitted = dt.datetime.fromisoformat(admission["admitted_at"].replace("Z", "+00:00"))
        for field, maximum in (("endpoint_checked_at", 3600), ("privacy_checked_at", 3600),
                               ("compatibility_checked_at", 3600), ("key_checked_at", 60)):
            for age in (maximum, maximum + 1, -1):
                with self.subTest(field=field, age=age):
                    changed = deepcopy(admission)
                    changed[field] = (admitted - dt.timedelta(seconds=age)).isoformat().replace("+00:00", "Z")
                    if age == maximum:
                        c.validate("HostedAdmission", changed)
                    else:
                        self.reject("HostedAdmission", changed)

    def test_bundle_bindings_route_and_ledger_history(self):
        bundle = self.fixture("bundle")
        for section in ("admission", "launch", "request", "result"):
            for field in ("run_id", "attempt_id", "config_hash", "grant_id"):
                changed = deepcopy(bundle)
                changed[section][field] = "f" * 64 if field.endswith("hash") else "other-synthetic-id"
                with self.subTest(section=section, field=field):
                    self.reject("HostedBundle", changed)
        mutations = (
            lambda b: b["calls"][0].update(requested_provider_slug="fictional/other"),
            lambda b: b["result"]["usage"][0].update(provider_slug="fictional/other"),
            lambda b: b["result"]["usage"][0].update(model_id="openai/gpt-oss-120b"),
            lambda b: b["calls"][0].update(reserved_nano_usd=0),
            lambda b: b["calls"][0].update(dispatch_at_ms=0, reserved_at_ms=1),
            lambda b: b["calls"][0].update(index=9),
            lambda b: b["calls"][0].update(retry_of="missing-request", transient_retry=True),
            lambda b: b["calls"][0].update(stream_id=b["calls"][0]["agent_stream_id"]),
            lambda b: b["calls"].append(deepcopy(b["calls"][0])),
            lambda b: b["result"]["usage"].append(deepcopy(b["result"]["usage"][0])),
            lambda b: b["result"]["usage"][0].update(request_id="other-request"),
            lambda b: b["result"]["usage"][0].update(completion_tokens=1025,
                        total_tokens=b["result"]["usage"][0]["prompt_tokens"] + 1025),
            lambda b: b["trace"]["records"][0].update(phase="dispatched"),
            lambda b: b["trace"]["records"][0].update(sequence=2),
            lambda b: b["trace"]["records"].pop(0),
            lambda b: b["ledger_after"].update(sequence=b["ledger_before"]["sequence"]),
            lambda b: b["ledger_after"].update(previous_hash="f" * 64),
            lambda b: b["ledger_after"]["grants"][-1].update(settled_nano_usd=0),
            lambda b: b["ledger_after"]["grants"][-1].update(state="reserved"),
            lambda b: b["result"]["agent_result"]["counts"].update(model_calls=9),
            lambda b: b["result"].update(trace_complete=False),
            lambda b: b["result"].update(task_elapsed_ms=300001),
        )
        for index, mutate in enumerate(mutations):
            with self.subTest(mutation=index):
                changed = deepcopy(bundle)
                mutate(changed)
                self.reject("HostedBundle", changed)

    def test_closed_top_level_contracts_and_sanitized_errors(self):
        for name in ("config", "admission", "launch", "request", "call", "usage", "result", "invocation",
                     "trace", "ledger", "bundle"):
            changed = self.fixture(name)
            changed["api_key"] = "synthetic-private-marker-DO-NOT-ECHO"
            with self.subTest(name=name), self.assertRaises(c.ContractError) as caught:
                c.validate("Hosted" + name.title(), changed)
            self.assertNotIn("synthetic-private-marker-DO-NOT-ECHO", str(caught.exception))

    def test_unknown_charge_and_crash_keep_entire_unspent_envelope(self):
        bundle = self.fixture("bundle")
        usage = bundle["result"]["usage"][0]
        usage.update(status="unknown", error_kind="transport_unknown", cost_decimal_usd=None,
                     cost_nano_usd=None, cost_missing_reason="response_lost")
        bundle["trace"]["records"][-1]["phase"] = "unknown"
        bundle["result"].update(comparison_valid=False)
        bundle["result"]["agent_result"]["status"] = "timeout"
        grant = bundle["ledger_after"]["grants"][-1]
        grant.update(state="unknown", settled_nano_usd=0,
                     outstanding_nano_usd=grant["granted_nano_usd"])
        c.validate("HostedBundle", bundle)
        for mutation in (
            lambda b: b["ledger_after"]["grants"][-1].update(outstanding_nano_usd=0, state="settled"),
            lambda b: b["ledger_after"]["grants"][-1].update(outstanding_nano_usd=1),
            lambda b: b["result"].update(comparison_valid=True),
            lambda b: b["result"]["agent_result"].update(status="completed"),
            lambda b: b["result"]["usage"][0].update(cost_decimal_usd="0", cost_nano_usd=0,
                                                        cost_missing_reason=None),
        ):
            changed = deepcopy(bundle)
            mutation(changed)
            self.reject("HostedBundle", changed)
        # A process disappearing after dispatch still holds the same whole grant.
        bundle["trace"]["records"].pop()
        bundle["result"]["trace_complete"] = False
        c.validate("HostedBundle", bundle)
        # Crash between durable intent and dispatch holds its grant as well.
        bundle["calls"][0]["dispatch_at_ms"] = None
        bundle["trace"]["records"].pop()
        bundle["result"]["usage"] = []
        bundle["result"]["agent_result"]["counts"]["model_calls"] = 0
        grant["generation_ids"] = []
        c.validate("HostedBundle", bundle)

    def test_prefunding_must_cover_all_eight_calls(self):
        bundle = self.fixture("bundle")
        # Rebind every affected receipt so rejection cannot be merely stale hash.
        bundle["admission"]["grant_nano_usd"] -= 1
        admission_hash = c.canonical_hash(bundle["admission"])
        for value in ([bundle["launch"], bundle["request"], bundle["result"]]
                      + bundle["calls"] + bundle["trace"]["records"]
                      + bundle["ledger_reserved"]["grants"]
                      + bundle["ledger_after"]["grants"]):
            value["admission_hash"] = admission_hash
        bundle["ledger_after"]["grants"][-1]["granted_nano_usd"] -= 1
        bundle["ledger_reserved"]["grants"][-1]["granted_nano_usd"] -= 1
        bundle["ledger_reserved"]["grants"][-1]["outstanding_nano_usd"] -= 1
        bundle["ledger_after"]["previous_hash"] = c.canonical_hash(bundle["ledger_reserved"])
        self.sync_invocation(bundle)
        self.reject("HostedBundle", bundle)

    def repeated_calls(self, count):
        bundle = self.fixture("bundle")
        call, usage = deepcopy(bundle["calls"][0]), deepcopy(bundle["result"]["usage"][0])
        records = deepcopy(bundle["trace"]["records"])
        bundle["calls"], bundle["result"]["usage"], bundle["trace"]["records"] = [], [], []
        for index in range(count):
            request_id, call_id = "request-%03d" % (index + 1), "model-%03d" % (index + 1)
            next_call, next_usage = deepcopy(call), deepcopy(usage)
            next_call.update(request_id=request_id, call_id=call_id, index=index + 1,
                             reserved_at_ms=20 * index, dispatch_at_ms=20 * index + 1)
            next_usage.update(request_id=request_id, call_id=call_id,
                              generation_id="fictional-generation-%03d" % (index + 1))
            bundle["calls"].append(next_call)
            bundle["result"]["usage"].append(next_usage)
            for offset, record in enumerate(records):
                row = deepcopy(record)
                row.update(request_id=request_id, call_id=call_id,
                           sequence=index * 3 + offset + 1, elapsed_ms=record["elapsed_ms"] + 20 * index)
                bundle["trace"]["records"].append(row)
        bundle["result"]["agent_result"]["counts"]["model_calls"] = count
        bundle["result"]["task_elapsed_ms"] = 20 * count
        grant = bundle["ledger_after"]["grants"][-1]
        grant.update(settled_nano_usd=usage["cost_nano_usd"] * count,
                     request_ids=[row["request_id"] for row in bundle["calls"]],
                     generation_ids=[row["generation_id"] for row in bundle["result"]["usage"]])
        return bundle

    def test_eight_total_calls_include_retry_and_calls_are_serial(self):
        bundle = self.repeated_calls(8)
        bundle["calls"][1].update(retry_of=bundle["calls"][0]["request_id"], transient_retry=True)
        bundle["result"]["usage"][0].update(status="failure", error_kind="transient")
        bundle["result"]["agent_result"].update(status="failed")
        bundle["result"]["agent_result"]["counts"]["retries"] = 1
        c.validate("HostedBundle", bundle)
        ninth = self.repeated_calls(9)
        self.reject("HostedBundle", ninth)
        overlap = deepcopy(bundle)
        overlap["calls"][1].update(reserved_at_ms=9)
        overlap["trace"]["records"][3]["elapsed_ms"] = 9
        self.reject("HostedBundle", overlap)
        for error_kind in ("permanent", "none"):
            changed = deepcopy(bundle)
            changed["result"]["usage"][0]["error_kind"] = error_kind
            self.reject("HostedBundle", changed)
        duplicate_generation = deepcopy(bundle)
        duplicate_generation["result"]["usage"][1]["generation_id"] = bundle["result"]["usage"][0]["generation_id"]
        self.reject("HostedBundle", duplicate_generation)

    def with_prior_grant(self, settled, outstanding=0):
        bundle = self.fixture("bundle")
        prior = deepcopy(bundle["ledger_after"]["grants"][0])
        prior.update(grant_id="prior-grant", run_id="prior-run", attempt_id="prior-attempt",
                     granted_nano_usd=settled + outstanding, settled_nano_usd=settled,
                     outstanding_nano_usd=outstanding, state="unknown" if outstanding else "settled",
                     request_ids=["prior-request"], generation_ids=["prior-generation"])
        bundle["ledger_before"].update(sequence=1, previous_hash="f" * 64, grants=[prior])
        ledger_hash = c.canonical_hash(bundle["ledger_before"])
        bundle["admission"]["ledger_hash"] = ledger_hash
        bundle["ledger_reserved"].update(sequence=2, previous_hash=ledger_hash)
        bundle["ledger_reserved"]["grants"].insert(0, deepcopy(prior))
        bundle["ledger_after"].update(sequence=3)
        bundle["ledger_after"]["grants"].insert(0, deepcopy(prior))
        admission_hash = c.canonical_hash(bundle["admission"])
        for row in ([bundle["launch"], bundle["request"], bundle["result"]] + bundle["calls"]
                    + bundle["trace"]["records"] + bundle["ledger_after"]["grants"][-1:]
                    + bundle["ledger_reserved"]["grants"][-1:]):
            row["admission_hash"] = admission_hash
        bundle["ledger_after"]["previous_hash"] = c.canonical_hash(bundle["ledger_reserved"])
        self.sync_invocation(bundle)
        return bundle

    def test_aggregate_lifetime_survives_prior_attempt_and_pending_charge(self):
        bundle = self.with_prior_grant(1000)
        c.validate("HostedBundle", bundle)
        bundle["ledger_after"]["grants"][0]["settled_nano_usd"] -= 1
        self.reject("HostedBundle", bundle)
        unresolved = self.with_prior_grant(0, 1000)
        self.reject("HostedBundle", unresolved)
        # Final observed charges fit; the prospective prefunding envelope does not.
        overflow = self.with_prior_grant(10000000000 - self.fixture("admission")["grant_nano_usd"] + 1)
        self.reject("HostedBundle", overflow)

    def test_key_capacity_rounds_down_while_debits_round_up(self):
        admission = self.fixture("admission")
        admission.update(key_effective_remaining_decimal_usd="0.0000827209",
                         key_effective_remaining_nano_usd=82720, grant_nano_usd=82720)
        c.validate("HostedAdmission", admission)
        admission["key_effective_remaining_nano_usd"] = 82721
        self.reject("HostedAdmission", admission)
        for raw in ("1e1", "NaN", "-0.1", "10.0000000001", 10.0):
            changed = self.fixture("admission")
            changed["key_limit_decimal_usd"] = raw
            self.reject("HostedAdmission", changed)
        admission.update(key_effective_remaining_decimal_usd="0.0000000009",
                         key_effective_remaining_nano_usd=1, grant_nano_usd=1)
        self.reject("HostedAdmission", admission)
        hidden_fraction = self.fixture("admission")
        hidden_fraction.update(key_limit_decimal_usd="9.0000000001", key_limit_nano_usd=9000000000,
                               key_effective_remaining_decimal_usd="9.0000000002",
                               key_effective_remaining_nano_usd=9000000000)
        self.reject("HostedAdmission", hidden_fraction)

    def test_input_bound_requires_supported_method_and_evidence(self):
        self.mutants("HostedCall", self.fixture("call"), {
            "input_tokens_upper_bound": [-1, 7169, True, 100.0],
            "input_bound_method": ["guess", "provider_report_after_dispatch"],
            "input_bound_evidence_hash": [None, "", "not-a-hash"],
        })
        bundle = self.fixture("bundle")
        bundle["calls"][0]["input_tokens_upper_bound"] = 99
        self.reject("HostedBundle", bundle)

    def test_intermediate_host_prefunding_snapshot_is_required(self):
        for mutation in (
            lambda b: b.pop("ledger_reserved"),
            lambda b: b["ledger_reserved"].update(sequence=0, previous_hash=None),
            lambda b: b["ledger_reserved"]["grants"].clear(),
            lambda b: b["ledger_reserved"]["grants"][-1].update(state="settled", outstanding_nano_usd=0),
            lambda b: b["ledger_reserved"]["grants"][-1].update(outstanding_nano_usd=1),
            lambda b: b["ledger_after"].update(previous_hash=c.canonical_hash(b["ledger_before"])),
        ):
            bundle = self.fixture("bundle")
            mutation(bundle)
            self.reject("HostedBundle", bundle)

    def test_completed_attempt_preserves_charged_transient_retry(self):
        bundle = self.repeated_calls(2)
        bundle["calls"][1].update(retry_of=bundle["calls"][0]["request_id"], transient_retry=True)
        bundle["result"]["usage"][0].update(status="failure", error_kind="transient")
        bundle["result"]["agent_result"]["counts"]["retries"] = 1
        self.assertEqual(bundle["result"]["agent_result"]["status"], "completed")
        self.assertEqual(bundle["ledger_after"]["grants"][-1]["settled_nano_usd"], 440)
        self.assertEqual(len(bundle["result"]["usage"]), 2)
        c.validate("HostedBundle", bundle)

    def rebind_config(self, bundle):
        config_hash = c.canonical_hash(bundle["config"])
        bundle["admission"]["config_hash"] = config_hash
        admission_hash = c.canonical_hash(bundle["admission"])
        for value in ([bundle["launch"], bundle["request"], bundle["result"]]
                      + bundle["calls"] + bundle["trace"]["records"]
                      + bundle["ledger_reserved"]["grants"][-1:]
                      + bundle["ledger_after"]["grants"][-1:]):
            value.update(config_hash=config_hash, admission_hash=admission_hash)
        bundle["ledger_after"]["previous_hash"] = c.canonical_hash(bundle["ledger_reserved"])
        self.sync_invocation(bundle)

    def sync_invocation(self, bundle):
        for key in ("config", "request", "admission"):
            bundle["invocation"][key] = deepcopy(bundle[key])
        bundle["invocation"]["reserved_grant"] = deepcopy(bundle["ledger_reserved"]["grants"][-1])
        bundle["invocation"]["reserved_ledger_hash"] = c.canonical_hash(bundle["ledger_reserved"])
        bundle["launch"]["invocation_hash"] = c.canonical_hash(bundle["invocation"])
        request_mount = next(row for row in bundle["launch"]["mounts"]
                             if row["target"] == "/run/mcpbench/request.json")
        request_mount["size_bytes"] = len(c.canonical_bytes(bundle["invocation"]))

    def test_terminal_charged_identity_drift_is_retained_as_failed_evidence(self):
        for field, actual in (("provider_slug", "fictional-provider/observed-wrong-route"),
                              ("model_id", "fictional/observed-wrong-model"),
                              ("upstream_version", "observed-v2")):
            with self.subTest(field=field):
                bundle = self.fixture("bundle")
                if field == "upstream_version":
                    bundle["config"].update(upstream_version="pinned-v1", version_missing_reason=None)
                    self.rebind_config(bundle)
                usage = bundle["result"]["usage"][0]
                usage.update(status="invalid_response", error_kind="invalid_response",
                             invalid_response={"issues": ["version_drift" if field == "upstream_version" else "route_drift"],
                                               "sanitized_response_hash": "a" * 64,
                                               "reported_token_lexemes": {}})
                usage[field] = actual
                if field == "upstream_version":
                    usage["version_missing_reason"] = None
                bundle["result"].update(comparison_valid=False)
                bundle["result"]["agent_result"]["status"] = "failed"
                self.assertEqual(usage["cost_nano_usd"], 220)
                self.assertEqual(bundle["ledger_after"]["grants"][-1]["settled_nano_usd"], 220)
                c.validate("HostedBundle", bundle)
                false_success = deepcopy(bundle)
                false_success["result"]["agent_result"]["status"] = "completed"
                false_success["result"]["comparison_valid"] = True
                self.reject("HostedBundle", false_success)
                continued = self.repeated_calls(2)
                if field == "upstream_version":
                    continued["config"].update(upstream_version="pinned-v1", version_missing_reason=None)
                    for row in continued["result"]["usage"]:
                        row.update(upstream_version="pinned-v1", version_missing_reason=None)
                    self.rebind_config(continued)
                continued["result"]["usage"][0] = deepcopy(usage)
                continued["result"].update(comparison_valid=False)
                continued["result"]["agent_result"]["status"] = "failed"
                self.reject("HostedBundle", continued)
                missing_charge = deepcopy(bundle)
                missing_charge["result"]["usage"][0].update(cost_decimal_usd=None, cost_nano_usd=None,
                                                            cost_missing_reason="response_lost")
                missing_charge["trace"]["records"][-1]["phase"] = "unknown"
                grant = missing_charge["ledger_after"]["grants"][-1]
                grant.update(state="unknown", settled_nano_usd=0,
                             outstanding_nano_usd=grant["granted_nano_usd"])
                c.validate("HostedBundle", missing_charge)
                grant.update(state="settled", outstanding_nano_usd=0)
                self.reject("HostedBundle", missing_charge)

    def test_invalid_token_observations_preserve_charge_without_valid_metrics(self):
        for raw in ("1025", "-1", '"not-an-integer"', "true", "1.5", "null"):
            with self.subTest(raw=raw):
                bundle = self.fixture("bundle")
                usage = bundle["result"]["usage"][0]
                usage.update(status="invalid_response", error_kind="invalid_response",
                             invalid_response={"issues": ["token_usage_invalid"],
                                               "sanitized_response_hash": "a" * 64,
                                               "reported_token_lexemes": {"completion_tokens": raw}})
                for field in ("prompt_tokens", "completion_tokens", "total_tokens", "reasoning_tokens",
                              "cache_read_tokens", "cache_write_tokens"):
                    usage[field] = None
                    usage[field + "_missing_reason"] = "invalid_response"
                bundle["result"].update(comparison_valid=False)
                bundle["result"]["agent_result"]["status"] = "failed"
                self.assertEqual(usage["cost_nano_usd"], 220)
                self.assertEqual(bundle["ledger_after"]["grants"][-1]["settled_nano_usd"], 220)
                c.validate("HostedBundle", bundle)
                malformed = deepcopy(bundle)
                malformed["result"]["usage"][0]["invalid_response"]["issues"] = ["malformed_response"]
                c.validate("HostedBundle", malformed)
                for mutation in (
                    lambda b: b["result"].update(comparison_valid=True),
                    lambda b: b["result"]["agent_result"].update(status="completed"),
                    lambda b: b["result"]["usage"][0].update(completion_tokens=0, completion_tokens_missing_reason=None),
                    lambda b: b["result"]["usage"][0]["invalid_response"].update(sanitized_response_hash=None),
                    lambda b: b["result"]["usage"][0]["invalid_response"]["reported_token_lexemes"].update(completion_tokens="{}"),
                    lambda b: b["result"]["usage"][0]["invalid_response"]["reported_token_lexemes"].update(completion_tokens="NaN"),
                    lambda b: b["result"]["usage"][0]["invalid_response"]["reported_token_lexemes"].update(untrusted_field="1"),
                ):
                    changed = deepcopy(bundle)
                    mutation(changed)
                    self.reject("HostedBundle", changed)
                continued = self.repeated_calls(2)
                continued["result"]["usage"][0] = deepcopy(usage)
                continued["result"].update(comparison_valid=False)
                continued["result"]["agent_result"]["status"] = "failed"
                self.reject("HostedBundle", continued)

    def test_invocation_is_complete_and_valid_before_any_output_exists(self):
        invocation = self.fixture("invocation")
        self.assertEqual(set(invocation), {"schema_version", "kind", "request", "config", "admission",
                                          "reserved_grant", "reserved_ledger_hash"})
        for key in ("request", "config", "admission", "reserved_grant"):
            self.assertIsInstance(invocation[key], dict)
        with patch.object(socket, "socket", side_effect=AssertionError("network forbidden")):
            c.validate_hosted_invocation(invocation)
            c.validate("HostedInvocation", invocation)
        for key in invocation:
            with self.subTest(missing=key):
                missing = deepcopy(invocation)
                missing.pop(key)
                self.reject("HostedInvocation", missing)
        self.mutants("HostedInvocation", invocation, {
            "kind": [None, "ollama", "mcpbench.hosted-invocation-v2", 1, ""],
            "request": [invocation["request"]["config_hash"]],
            "config": [invocation["request"]["config_hash"]],
            "admission": [invocation["request"]["admission_hash"]],
            "reserved_grant": [invocation["request"]["grant_id"]],
            "reserved_ledger_hash": [invocation["admission"]["ledger_hash"], None],
            "oracle": [{}], "expected_state": [{}], "api_key": ["synthetic-marker-only"],
            "ledger_before": [{}], "ledger_after": [{}], "ledger_reserved": [{}],
            "calls": [[]], "result": [{}], "trace": [{}],
        })

    def test_invocation_config_admission_grant_identity_and_amounts_bind(self):
        invocation = self.fixture("invocation")
        for section, fields in {
            "request": ("run_id", "attempt_id", "config_hash", "admission_hash", "grant_id"),
            "admission": ("run_id", "attempt_id", "config_hash", "grant_id", "grant_nano_usd"),
            "reserved_grant": ("run_id", "attempt_id", "config_hash", "admission_hash", "grant_id",
                               "granted_nano_usd", "outstanding_nano_usd", "settled_nano_usd"),
        }.items():
            for field in fields:
                with self.subTest(section=section, field=field):
                    changed = deepcopy(invocation)
                    old = changed[section][field]
                    changed[section][field] = old + 1 if type(old) is int else "f" * 64 if field.endswith("hash") else "other-id"
                    self.reject("HostedInvocation", changed)
        for field, value in (("state", "settled"), ("request_ids", ["prior-request"]),
                             ("generation_ids", ["prior-generation"]), ("api_key", "synthetic-marker-only")):
            changed = deepcopy(invocation)
            changed["reserved_grant"][field] = value
            self.reject("HostedInvocation", changed)
        changed = deepcopy(invocation)
        changed["config"]["request_fee_nano_usd"] += 1
        self.reject("HostedInvocation", changed)

    def test_bundle_binds_invocation_and_existing_request_mount(self):
        bundle = self.fixture("bundle")
        c.validate("HostedBundle", bundle)
        for mutate in (
            lambda b: b.pop("invocation"),
            lambda b: b["invocation"]["request"].update(prompt="Different synthetic task"),
            lambda b: b["invocation"].update(reserved_ledger_hash="f" * 64),
            lambda b: b["launch"].update(invocation_hash="f" * 64),
            lambda b: b["invocation"]["reserved_grant"].update(granted_nano_usd=1),
        ):
            changed = deepcopy(bundle)
            mutate(changed)
            self.reject("HostedBundle", changed)
        request_mount = next(row for row in bundle["launch"]["mounts"]
                             if row["target"] == "/run/mcpbench/request.json")
        self.assertEqual(request_mount["size_bytes"], len(c.canonical_bytes(bundle["invocation"])))
        self.assertEqual(len(bundle["launch"]["mounts"]), 4)
        request_mount["size_bytes"] -= 1
        self.reject("HostedBundle", bundle)


if __name__ == "__main__":
    unittest.main()
