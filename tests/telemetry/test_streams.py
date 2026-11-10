"""Separate producer clocks and immutable raw evidence acceptance."""
from copy import deepcopy
import unittest

from contracts.validate import ContractError, validate_event_stream
from eval.runner import Artifacts
from launcher import test_run as harness


class SourceStreamAcceptance(unittest.TestCase):
    def setUp(self):
        self.harness = harness.LauncherTests(methodName='runTest')
        self.harness.setUp()
        self.addCleanup(self.harness.doCleanups)

    def test_actual_launcher_preserves_restarted_agent_verifier_streams(self):
        h = self.harness
        result = h.run_attempt()
        files = Artifacts(h.launcher.paths['evaluator'])
        agent = files.read_jsonl('events/agent.jsonl')
        verifier = files.read_jsonl('events/verifier.jsonl')
        mcp_original = files.read_jsonl('events/mcp.jsonl')
        mcp_final = files.read_jsonl('events/mcp-final.jsonl')
        # Independent process origins deliberately reuse these identifiers.
        self.assertEqual(agent[0]['event_id'], verifier[0]['event_id'])
        self.assertEqual(agent[0]['sequence'], verifier[0]['sequence'])
        self.assertEqual(agent[0]['source'], verifier[0]['source'])
        for stream in (agent, verifier, mcp_original, mcp_final):
            validate_event_stream(stream)
        with self.assertRaises(ContractError):
            validate_event_stream(agent + verifier)
        self.assertEqual(mcp_original, mcp_final[:len(mcp_original)])
        evaluation = files.read(result['outputs']['evaluation'], 'EvaluationResult')
        self.assertEqual(evaluation['metrics']['verifier_calls'], 2)
        self.assertTrue(evaluation['artifact_complete'])
        self.assertTrue(evaluation['comparison_valid'])

    def test_actual_launcher_rejects_lost_verifier_evidence(self):
        h = self.harness
        h.transport.bad_trace = 'verifier'
        with self.assertRaisesRegex(ValueError, 'launcher quarantined'):
            h.run_attempt()
        files = Artifacts(h.launcher.paths['evaluator'])
        # Original correctness already exists; missing verification must not erase it.
        self.assertTrue(files.load('evidence/original.json')['original_pass'])
        self.assertFalse((files.root / 'evidence/evaluation.json').exists())


if __name__ == '__main__':
    unittest.main()
