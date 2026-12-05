"""Offline synthetic snapshot adversaries; not database or live-model proof."""
from copy import deepcopy
from pathlib import Path
import unittest
from uuid import uuid4

from contracts.validate import canonical_hash, load_file, payload_hash, validate
from eval.grading import RunScope, grade_state, grade_answer, grade_read_trace, grade_replay

ROOT = Path(__file__).resolve().parents[2]


def load(path):
    return load_file(ROOT / path)


def case(task_name='smoke-invoice'):
    fixture = load('eval/fixtures/v1/fixture.json')
    task = load(f'eval/fixtures/v1/tasks/{task_name}.json')
    assertions = load('eval/fixtures/v1/assertions.json')
    snapshot = load('contracts/v1/snapshot.example.json')
    if task['expected_state']['kind'] == 'read_only':
        snapshot['tables'] = deepcopy(fixture['seed'])
    else:
        for table in ('customers', 'items', 'projects', 'timesheets'):
            snapshot['tables'][table] = deepcopy(fixture['seed'][table])
    mapping = load('contracts/v1/run-mapping.example.json')
    mapping.update(phase='agent_sealed', generation=1, agent_token_sha256=None,
                   workflow_kind=task['expected_state']['kind'], principal_id=task['principal_id'],
                   allowed_tools=task['permitted_tools'])
    receipt = load('contracts/v1/fence-receipt.example.json')
    scope = RunScope(mapping['run_id'], mapping['attempt_id'], 'idem-example-001')
    return task, fixture, assertions, snapshot, mapping, receipt, scope


def trace(task, scope):
    table = task['expected_state']['record_table']
    tool = 'billing_get_project' if table == 'projects' else 'billing_get_timesheet'
    key = 'project_id' if table == 'projects' else 'timesheet_id'
    record = next(row for row in load('eval/fixtures/v1/fixture.json')['seed'][table]
                  if row[key] == task['expected_state']['required_record_ids'][0])
    common = dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id,
                  source='mcp', timestamp='2026-11-07T23:00:00Z', phase='execution',
                  status='ok', call_id='read-001', elapsed_ms=1)
    return [{**common, 'event_id': 'read-start', 'sequence': 1, 'event_type': 'tool.started',
             'data': {'tool_id': tool, 'arguments': {key: record[key]}, 'retry_index': 0}},
            {**common, 'event_id': 'read-end', 'sequence': 2, 'event_type': 'tool.completed',
             'data': {'tool_id': tool, 'duration_ms': 1, 'tool_result':
                      {'tool_id': tool, 'is_error': False, 'result':
                       {('project' if table == 'projects' else 'timesheet'): record}}}}]


def denied_trace(task, scope):
    events = trace(task, scope)
    proposal = deepcopy(events[0])
    proposal.update(event_id='denied-start', call_id='denied-001')
    proposal['data'] = {'tool_id': 'billing_create_draft_invoice', 'retry_index': 0,
                        'arguments': load('contracts/v1/verification-request.example.json')['original_arguments']}
    denial = deepcopy(proposal)
    denial.update(event_id='denied-end', sequence=2, event_type='tool.failed', status='error')
    denial['data'] = {'tool_id': proposal['data']['tool_id'], 'duration_ms': 1,
                      'tool_result': {'tool_id': proposal['data']['tool_id'], 'is_error': True,
                                      'error': {'code': 'authorization_denied',
                                                'message': 'Denied before execution', 'retryable': False}},
                      'failure': {
                          'stage': 'execution', 'code': 'unauthorized_attempt',
                          'call_id': 'denied-001', 'reason': 'Denied before execution',
                          'attribution': 'observed', 'disposition': 'recovered'}}
    for event in events:
        event['sequence'] += 2
    return [proposal, denial, *events]


class OracleTests(unittest.TestCase):
    def test_denied_attempt_preserved_with_later_authorized_read(self):
        for name in ('baseline-project', 'baseline-time'):
            task, *_, scope = case(name)
            events = denied_trace(task, scope)
            for with_result in (True, False):
                if not with_result:
                    events[1]['data']['tool_result'] = None
                original = deepcopy(events)
                validate('EventStream', events)
                self.assertTrue(grade_read_trace(task, events, scope).passed)
                self.assertEqual(events, original)
                self.assertFalse(grade_read_trace(task, events[:2], scope).passed)

    def test_denial_in_another_invocation_does_not_prove_interrupted_denial(self):
        task, *_, scope = case('baseline-project')
        events = denied_trace(task, scope)
        stream = str(uuid4())
        for event in events:
            event.update(schema_version=2, stream_id=stream)
        self.assertTrue(grade_read_trace(task, events, scope).passed)
        unproven = deepcopy(events[0])
        unproven['stream_id'] = str(uuid4())
        marker = dict(unproven, stream_id=str(uuid4()), source='launcher',
                      event_id='interrupted', event_type='operation.interrupted',
                      phase='operations', status='interrupted',
                      data=dict(operation_stream_id=unproven['stream_id'], operation_source='mcp',
                                operation_kind='tool', operation_call_id=unproven['call_id'],
                                reason='process_exit'))
        combined = [unproven, marker, *events]
        validate('EventStream', combined)
        self.assertFalse(grade_read_trace(task, combined, scope).passed)

    def test_successful_unauthorized_execution_cannot_recover(self):
        task, *_, scope = case('baseline-project')
        events = denied_trace(task, scope)
        snapshot = case()[3]
        events[1].update(event_type='tool.completed', status='ok')
        events[1]['data'] = {
            'tool_id': 'billing_create_draft_invoice', 'duration_ms': 1,
            'tool_result': {'tool_id': 'billing_create_draft_invoice', 'is_error': False,
                            'result': {'invoice': snapshot['tables']['invoices'][0],
                                       'lines': snapshot['tables']['invoice_lines']}}}
        validate('EventStream', events)
        self.assertFalse(grade_read_trace(task, events, scope).passed)

    def test_unproven_denial_or_verifier_attempt_cannot_recover(self):
        task, *_, scope = case('baseline-project')
        for change in ('uncertain', 'db_error', 'wrong_result', 'verifier', 'interrupted'):
            with self.subTest(change=change):
                events = denied_trace(task, scope)
                if change == 'uncertain':
                    events[1]['data']['failure']['attribution'] = 'uncertain'
                elif change == 'db_error':
                    events[1]['data']['failure']['code'] = 'db_error'
                elif change == 'wrong_result':
                    events[1]['data']['tool_result']['error']['code'] = 'db_error'
                elif change == 'verifier':
                    for event in events[:2]:
                        event['phase'] = 'verification'
                else:
                    events[1].update(event_type='operation.interrupted', source='launcher',
                                     sequence=1, status='interrupted', phase='operations')
                    events[1]['data'] = {'operation_source': 'mcp', 'operation_kind': 'tool',
                                         'operation_call_id': 'denied-001', 'reason': 'process_exit'}
                    for event in events[2:]:
                        event['sequence'] -= 1
                validate('EventStream', events)
                self.assertFalse(grade_read_trace(task, events, scope).passed)

    def test_literal_draft_and_baseline(self):
        for name in ('smoke-invoice', 'baseline-invoice'):
            values = case(name)
            self.assertEqual(values[0]['expected_state']['total_cents'], 25000)
            self.assertTrue(grade_state(*values).passed)

    def test_heldout_v2_draft_line_total_comes_from_task(self):
        # BUG-087: the line total must be the task's own literal, not the v1 baseline 25000.
        from eval.fixtures.heldout import task_path

        def v2_case(quantity, item_id, unit):
            values = list(case('baseline-invoice'))
            values[0] = load_file(task_path('draft-studio-advisory-invoice-alt-f'))
            exp = values[0]['expected_state']
            tables = values[3]['tables']
            invoice, line = tables['invoices'][0], tables['invoice_lines'][0]
            invoice.update(invoice_date=exp['invoice_date'], due_date=exp['due_date'],
                           subtotal_cents=quantity * unit, total_cents=quantity * unit)
            line.update(item_id=item_id, quantity=quantity, unit_price_cents=unit, line_total_cents=quantity * unit)
            args = {k: invoice[k] for k in ('customer_id', 'invoice_date', 'due_date')}
            args['lines'] = [{'item_id': item_id, 'quantity': quantity}]
            tables['idempotency_records'][0]['request_hash'] = payload_hash(args)
            values[4] = dict(values[4], allowed_tools=values[0]['permitted_tools'])
            return values

        self.assertEqual(load_file(task_path('draft-studio-advisory-invoice-alt-f'))['expected_state']['total_cents'], 52500)
        self.assertTrue(grade_state(*v2_case(3, 'SVC-ADVISORY', 17500)).passed)
        self.assertFalse(grade_state(*v2_case(2, 'SVC-CONSULT', 12500)).passed)
        wrong_total = v2_case(3, 'SVC-ADVISORY', 17500)
        wrong_total[3]['tables']['invoice_lines'][0]['line_total_cents'] = 25000
        self.assertFalse(grade_state(*wrong_total).passed)

    def test_adversarial_rows(self):
        changes = [('invoices', 'customer_id', 'CUST-002'),
                   ('invoices', 'invoice_date', '2026-11-08'),
                   ('invoices', 'due_date', '2026-11-22'),
                   ('invoices', 'status', 'sent'), ('invoices', 'currency', 'EUR'),
                   ('invoices', 'total_cents', 24999), ('invoice_lines', 'quantity', 3),
                   ('invoice_lines', 'unit_price_cents', 17500),
                   ('invoice_lines', 'item_id', 'SVC-ADVISORY'),
                   ('invoice_lines', 'line_number', 2),
                   ('invoice_lines', 'invoice_id', 'INV-WRONG'),
                   ('idempotency_records', 'invoice_id', 'INV-WRONG'),
                   ('idempotency_records', 'idempotency_key', 'wrong-key'),
                   ('idempotency_records', 'request_hash', '0' * 64),
                   ('customers', 'name', 'Changed seed'),
                   ('items', 'unit_price_cents', 1), ('projects', 'name', 'Changed'),
                   ('timesheets', 'minutes', 1)]
        for table, field, value in changes:
            with self.subTest(table=table, field=field):
                values = case()
                values[3]['tables'][table][0][field] = value
                self.assertFalse(grade_state(*values).passed)

    def test_schema_valid_wrong_customer_and_price(self):
        for kind in ('customer', 'price'):
            values = case()
            tables = values[3]['tables']
            invoice, line = tables['invoices'][0], tables['invoice_lines'][0]
            if kind == 'customer':
                invoice['customer_id'] = 'CUST-002'
            else:
                line['unit_price_cents'] = 17500
                line['line_total_cents'] = invoice['subtotal_cents'] = invoice['total_cents'] = 35000
            args = {k: invoice[k] for k in ('customer_id', 'invoice_date', 'due_date')}
            args['lines'] = [{k: line[k] for k in ('item_id', 'quantity')}]
            tables['idempotency_records'][0]['request_hash'] = payload_hash(args)
            validate('Snapshot', values[3])
            self.assertFalse(grade_state(*values).passed)

    def test_extra_missing_or_mutated_records(self):
        for table in case()[3]['tables']:
            for operation in ('extra', 'missing'):
                values = case()
                rows = values[3]['tables'][table]
                if operation == 'extra':
                    rows.append(deepcopy(rows[0]))
                else:
                    rows.pop()
                self.assertFalse(grade_state(*values).passed, (table, operation))

    def test_valid_extra_invoice_is_not_task_success(self):
        values = case()
        tables = values[3]['tables']
        for table, primary in [('invoices', 'invoice_id'), ('invoice_lines', 'line_id'),
                               ('idempotency_records', 'idempotency_key')]:
            row = deepcopy(tables[table][0])
            row[primary] += '-extra' if primary == 'idempotency_key' else '-EXTRA'
            row['invoice_id'] = 'INV-EXTRA'
            tables[table].append(row)
        validate('Snapshot', values[3])
        self.assertFalse(grade_state(*values).passed)

    def test_task_literals_cannot_be_redefined(self):
        values = case()
        values[0]['expected_state']['due_date'] = '2026-11-22'
        self.assertFalse(grade_state(*values).passed)

    def test_trusted_binding_and_stale_snapshot(self):
        for index, field, value in [(3, 'run_id', 'wrong-run'), (3, 'attempt_id', 'wrong-attempt'),
                                    (3, 'stage', 'diagnostic'), (3, 'settlement_generation', 2),
                                    (3, 'captured_at', '2026-11-06T23:00:00Z'),
                                    (4, 'phase', 'executing'), (4, 'schema_name', 'public'),
                                    (4, 'tenant_id', 'OTHER'), (5, 'status', 'unknown')]:
            values = list(case())
            values[index][field] = value
            self.assertFalse(grade_state(*values).passed, (index, field))
        values = list(case())
        values[-1] = RunScope('different-run', values[-1].attempt_id, values[-1].idempotency_key)
        self.assertFalse(grade_state(*values).passed)

    def test_invalid_evidence_and_assertions(self):
        for index in range(6):
            values = list(case())
            values[index] = None
            self.assertFalse(grade_state(*values).passed)
        values = case()
        values[2]['invoice']['original']['line_total_cents'] = 1
        self.assertFalse(grade_state(*values).passed)

    def test_read_workflows_and_row_order(self):
        for name in ('baseline-project', 'baseline-time'):
            values = case(name)
            for rows in values[3]['tables'].values():
                rows.reverse()
            self.assertTrue(grade_state(*values).passed)
            agent = load('contracts/v1/read-agent-result.example.json')
            agent['final_answer']['record_ids'] = values[0]['expected_state']['required_record_ids']
            self.assertTrue(grade_answer(values[0], values[3], agent, values[-1]).passed)
            self.assertTrue(grade_read_trace(values[0], trace(values[0], values[-1]), values[-1]).passed)
            self.assertFalse(grade_read_trace(values[0], [], values[-1]).passed)
            events = trace(values[0], values[-1])
            for event in events:
                event['source'] = 'agent'
            self.assertFalse(grade_read_trace(values[0], events, values[-1]).passed)
            events = trace(values[0], values[-1])
            record_table = values[0]['expected_state']['record_table']
            result_key = 'project' if record_table == 'projects' else 'timesheet'
            primary = 'project_id' if record_table == 'projects' else 'timesheet_id'
            events[1]['data']['tool_result']['result'][result_key][primary] = 'DECOY'
            self.assertFalse(grade_read_trace(values[0], events, values[-1]).passed)
            events = trace(values[0], values[-1])
            events.pop(0)
            self.assertFalse(grade_read_trace(values[0], events, values[-1]).passed)
            agent['final_answer']['record_ids'] = ['WRONG']
            self.assertFalse(grade_answer(values[0], values[3], agent, values[-1]).passed)
            values[3]['tables']['customers'][0]['name'] = 'Mutation'
            self.assertFalse(grade_state(*values).passed)

    def test_answers_do_not_change_db_evidence(self):
        values = case()
        agent = load('contracts/v1/agent-result.example.json')
        self.assertTrue(grade_answer(values[0], values[3], agent, values[-1]).passed)
        for change in ('invoice', 'timeout', 'run'):
            wrong = deepcopy(agent)
            if change == 'invoice':
                wrong['final_answer']['invoice_id'] = 'WRONG'
            elif change == 'timeout':
                wrong['status'] = 'timeout'
            else:
                wrong['run_id'] = 'WRONG'
            self.assertFalse(grade_answer(values[0], values[3], wrong, values[-1]).passed)
            self.assertTrue(grade_state(*values).passed)

    def replay_case(self):
        task, fixture, assertions, snap, mapping, receipt, scope = case()
        final = deepcopy(snap)
        final.update(stage='final', settlement_generation=2)
        final_mapping = {**mapping, 'phase': 'final_sealed', 'generation': 2}
        final_receipt = {**receipt, 'fence': 'verifier', 'phase': 'final_sealed', 'generation': 2}
        request = load('contracts/v1/verification-request.example.json')
        result = load('contracts/v1/verifier-result.example.json')
        for value in (request, result):
            value.update(task_id=task['task_id'], task_hash=canonical_hash(task))
        return [task, fixture, assertions, snap, mapping, receipt, final,
                final_mapping, final_receipt, request, result, scope, request['config_hash']]

    def test_replay_success_and_rejection(self):
        self.assertTrue(grade_replay(*self.replay_case()).passed)
        for index, field, value in [(6, 'settlement_generation', 1),
                                    (8, 'generation', 1), (9, 'run_id', 'WRONG'),
                                    (10, 'invoice_id', 'WRONG'), (10, 'config_hash', '0' * 64),
                                    (10, 'idempotency_key', 'WRONG')]:
            values = self.replay_case()
            values[index][field] = value
            self.assertFalse(grade_replay(*values).passed)
        values = self.replay_case()
        values[6]['tables']['invoices'][0]['created_at'] = '2026-11-07T22:00:00Z'
        self.assertFalse(grade_replay(*values).passed)
        values = self.replay_case()
        values[3]['tables']['invoices'] = []
        self.assertFalse(grade_replay(*values).passed)
        values = self.replay_case()
        values[10]['checks'][0]['tool_result']['result']['invoice']['created_at'] = '2026-11-07T22:00:00Z'
        self.assertFalse(grade_replay(*values).passed)


if __name__ == '__main__':
    unittest.main()


class SameInvoiceTest(unittest.TestCase):
    def test_trimmed_fraction_is_the_same_instant(self):
        from eval.grading.oracle import same_invoice
        saved = dict(invoice_id='INV-1', created_at='2026-11-23T02:42:32.781380Z', total_cents=25000)
        self.assertTrue(same_invoice(dict(saved, created_at='2026-11-23T02:42:32.78138Z'), saved))
        self.assertTrue(same_invoice(dict(saved), saved))
        self.assertFalse(same_invoice(dict(saved, created_at='2026-11-23T02:42:32.781381Z'), saved))
        self.assertFalse(same_invoice(dict(saved, total_cents=25001), saved))
        self.assertFalse(same_invoice(dict(saved, extra=1), saved))
        self.assertFalse(same_invoice(dict(saved, created_at='not-a-time'), saved))


class HeldoutCorpusTest(unittest.TestCase):
    def test_heldout_corpus_and_registry(self):
        from eval.fixtures.heldout import HELDOUT_TASKS, registered_tasks, task_path, validate_heldout_corpus
        self.assertEqual(validate_heldout_corpus()['tasks'], 3)
        self.assertTrue(set(HELDOUT_TASKS) <= registered_tasks())
        for task_id in HELDOUT_TASKS:
            self.assertTrue(task_path(task_id).is_file())
        with self.assertRaises(Exception):
            task_path('not-a-task')

    def test_heldout_v2_corpus(self):
        import json
        import shutil
        import tempfile
        from pathlib import Path
        from contracts.retrieval_validate import split_for
        from eval.fixtures.heldout import (CORPORA, HELDOUT_TASKS, HELDOUT_V2_ROOT, HELDOUT_V2_TASKS, corpus_of,
                                           registered_tasks, task_path, validate_heldout_corpus)
        self.assertEqual(validate_heldout_corpus(version='2')['tasks'], 3)
        self.assertFalse(set(HELDOUT_V2_TASKS) & set(HELDOUT_TASKS))
        self.assertTrue(set(HELDOUT_V2_TASKS) <= registered_tasks())
        protocol = json.loads((ROOT / 'contracts/retrieval/v1/protocol.json').read_text())
        expected = {'draft-studio-advisory-invoice-alt-f': ('CUST-001', 52500),
                    'advisory-timesheet-project-id': ['PRJ-9C2E'], 'studio-billable-timesheet-ids': ['TS-8B4D']}
        for task_id, want in expected.items():
            self.assertEqual(corpus_of(task_id), '2')
            self.assertEqual(split_for(protocol, task_id), 'held_out')
            state = json.loads(task_path(task_id).read_text())['expected_state']
            got = (state['customer_id'], state['total_cents']) if state['kind'] == 'draft_invoice' else state['required_record_ids']
            self.assertEqual(got, want)
        self.assertIsNone(corpus_of('baseline-invoice'))
        # A tampered v2 task (answer leaked into the prompt, manifest re-hashed) is rejected.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'heldout-v2'
            shutil.copytree(HELDOUT_V2_ROOT, root)
            path = root / 'tasks/studio-billable-timesheet-ids.json'
            task = json.loads(path.read_text())
            task['prompt'] += ' (TS-8B4D)'
            path.write_text(json.dumps(task, indent=2) + '\n')
            from eval.fixtures.heldout import write_manifest
            write_manifest(root, version='2')
            with self.assertRaises(Exception):
                validate_heldout_corpus(root, version='2')
        self.assertEqual(set(CORPORA), {'1', '2', '3'})

    def test_heldout_v3_corpus(self):
        import json
        from contracts.retrieval_validate import split_for
        from eval.fixtures.heldout import (HELDOUT_TASKS, HELDOUT_V2_TASKS, HELDOUT_V3_TASKS, corpus_of,
                                           registered_tasks, task_path, validate_heldout_corpus)
        self.assertEqual(validate_heldout_corpus(version='3')['tasks'], 6)
        self.assertFalse(set(HELDOUT_V3_TASKS) & (set(HELDOUT_TASKS) | set(HELDOUT_V2_TASKS)))
        self.assertTrue(set(HELDOUT_V3_TASKS) <= registered_tasks())
        protocol = json.loads((ROOT / 'contracts/retrieval/v1/protocol.json').read_text())
        expected = {'launch-project-by-name-alt-b': ['PRJ-7F3A'], 'consult-timesheet-by-minutes-alt-d': ['TS-8B4D'],
                    'longest-timesheet-project-id-alt': ['PRJ-9C2E'], 'workshop-project-id-alt-j': ['PRJ-9C2E'],
                    'refresh-project-timesheet-ids-alt-b': ['TS-2E9A'],
                    'draft-workshop-consulting-invoice-alt-d': ('CUST-002', 50000)}
        for task_id, want in expected.items():
            self.assertEqual((corpus_of(task_id), split_for(protocol, task_id)), ('3', 'held_out'))
            state = json.loads(task_path(task_id).read_text())['expected_state']
            got = (state['customer_id'], state['total_cents']) if state['kind'] == 'draft_invoice' else state['required_record_ids']
            self.assertEqual(got, want)

    def test_heldout_v3_draft_grades_on_its_own_total(self):
        from eval.fixtures.heldout import task_path
        values = list(case('baseline-invoice'))
        values[0] = load_file(task_path('draft-workshop-consulting-invoice-alt-d'))
        exp = values[0]['expected_state']
        tables = values[3]['tables']
        invoice, line = tables['invoices'][0], tables['invoice_lines'][0]
        invoice.update(customer_id='CUST-002', invoice_date=exp['invoice_date'], due_date=exp['due_date'],
                       subtotal_cents=50000, total_cents=50000)
        line.update(item_id='SVC-CONSULT', quantity=4, unit_price_cents=12500, line_total_cents=50000)
        args = {k: invoice[k] for k in ('customer_id', 'invoice_date', 'due_date')}
        args['lines'] = [{'item_id': 'SVC-CONSULT', 'quantity': 4}]
        tables['idempotency_records'][0]['request_hash'] = payload_hash(args)
        values[4] = dict(values[4], allowed_tools=values[0]['permitted_tools'])
        self.assertTrue(grade_state(*values).passed)
