"""Synthetic delivery recovery, using local state and no network transports."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / 'skills/omni-artifact-accelerator/scripts'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B = load('delivery_bridge', S / 'execution_bridge.py')
P = B.P
N = P.routing_helper('net_new_delivery')
G = load('delivery_fixtures', ROOT / 'tests/stage_gate_fixture.py')


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'example'
        P.init(self.root, 'Synthetic service measures', 'net-new', 'dashboard', branding='none')

    def view(self, **options):
        return B.call(self.root, 'execution_status', {'view': 'delivery', **options})

    def test_cold_resume_preserves_decisions_and_private_notes(self):
        start = self.root / 'START_HERE.md'
        old = start.read_bytes()
        note = b'\nPrivate project note.\n'
        P.private_write(start, old + note, replace=True)
        first = self.view()
        self.assertIn('decisions.md', first['valid_refs'])
        self.assertFalse(first['publication_authorized'])
        self.assertEqual(old + note, start.read_bytes())
        self.assertEqual(P.update_delivery_summary(self.root, {}), 'current')
        current = start.read_bytes()
        self.assertTrue(current.endswith(note))
        self.assertIn(first['state_digest'][:16].encode(), current)
        second = self.view(since=first['state_digest'])
        self.assertTrue(second['unchanged_since'])
        self.assertFalse(second['prompt_again'])
        self.assertEqual(second['operation_key'], first['operation_key'])
        self.assertEqual(start.read_bytes(), current)
        result = subprocess.run([sys.executable, '-I', '-S', '-B', str(S / 'analyst_project.py'),
                                 'delivery', '--project', str(self.root)], capture_output=True, timeout=60, check=True)
        self.assertEqual(json.loads(result.stdout)['operation_key'], first['operation_key'])
        P.private_write(self.root / 'decisions.md', b'Needs reconciliation', replace=True)
        self.assertEqual(self.view()['next_action'], 'reconcile_decisions')

    def test_pause_is_durable_never_grants_authority_or_retries(self):
        first = self.view()
        def send(reason, revision):
            relative = 'inputs/' + reason + '.json'
            P.write_json(self.root / relative, {'state_digest': revision, 'reason': reason},
                         replace=(self.root / relative).exists())
            return B.call(self.root, 'execution_record', {'operation': 'delivery_wait', 'request': relative})
        self.assertEqual(send('declined', first['state_digest'])['status'], 'paused')
        wait = self.view(action='stage')
        self.assertFalse(wait['prompt_again'])
        self.assertEqual(wait['next_action'], 'declined')
        self.assertNotEqual(wait['state_digest'], first['state_digest'])
        self.assertFalse(wait['operation_available'])
        self.assertFalse(send('declined', wait['state_digest'])['external_mutations_authorized'])
        with self.assertRaises(ValueError):
            send('resume_requested', '0' * 64)
        with self.assertRaises(ValueError):
            send('approved', wait['state_digest'])
        self.assertFalse(send('resume_requested', wait['state_digest'])['publication_authorized'])
        self.assertEqual(self.view()['state'], first['state'])

    def test_scoped_actions_and_outdated_state(self):
        current = self.view()
        blocked = self.view(action='publish', since='0' * 64)
        self.assertEqual(blocked['next_action'], 'refresh_state')
        self.assertFalse(blocked['operation_available'])
        self.assertNotEqual(self.view(action='publish')['operation_key'], self.view(action='stage')['operation_key'])
        self.assertFalse(self.view(action='rollback')['operation_available'])
        self.assertFalse(self.view(action='verify')['operation_available'])
        for request in ({'action': 'discard'}, {'surface': 'app', 'action': 'stage'}, {'since': 'invalid'},
                        {'approval': True}):
            with self.assertRaises(ValueError):
                self.view(**request)
        self.assertEqual(self.view()['state_digest'], current['state_digest'])

    def test_report_stays_local_and_distinct_from_other_outputs(self):
        gate = {'host_checkpoint': {'action': 'check_release_authority'}, 'release_ready': True}
        self.assertEqual(N._decide(gate, {}, ['report'], [], [], True)[1], 'prepare_report_handoff')
        for state, expected in [('active', 'locate_attempt'), ('reserved', 'locate_attempt'),
                                ('interrupted', 'restore_task'), ('stale', 'refresh_task_evidence')]:
            self.assertEqual(N._decide(gate, {'tasks': [{'status': state}]}, ['app'], [], [], True)[1], expected)
        base = dict(self.view(), state='awaiting_authorization', surfaces=['app', 'dashboard'])
        self.assertEqual(N.plan(self.root, P, base, {'action': 'stage'})['next_action'], 'select_destination')
        draft = dict(base, draft_readback=['app'])
        self.assertFalse(N.plan(self.root, P, draft, {'action': 'stage', 'surface': 'app'})['operation_available'])
        plan = N.plan(self.root, P, draft, {'action': 'publish', 'surface': 'app'})
        self.assertEqual(plan['operation'], 'app-publish')
        self.assertFalse(plan['publication_authorized'])
        with patch.object(N.os, 'name', 'nt'):
            windows = N.plan(self.root, P, draft, {'action': 'publish', 'surface': 'app'})
        self.assertIn('Windows Hello', windows['message'])
        self.assertFalse(windows['publication_authorized'])
        self.assertFalse(N.plan(self.root, P, dict(base, surfaces=['report']), {'action': 'publish'})['supported_native_write'])

    def test_attempt_survives_interruption_and_blocks_second_submission(self):
        directory = self.root / '.native-write-gate'
        directory.mkdir(mode=0o700)
        key = '3' * 64
        P.write_json(directory / (key + '.json'), {'binding': {'action': 'publish_main_draft'}, 'operation_key': key})
        first = self.view()
        self.assertEqual(first['state'], 'reconcile')
        self.assertFalse(self.view(action='publish')['operation_available'])
        self.assertFalse(first['retry_automatically'])
        self.assertNotIn(key, json.dumps(first))
        directory = self.root / '.omni-native' / 'executions' / ('4' * 64)
        directory.mkdir(parents=True, mode=0o700)
        P.write_json(directory / 'intent.json', {'status': 'intent_persisted'})
        self.assertEqual(self.view(action='verify')['operation'], 'reconcile')

    def test_elapsed_labels_are_bounded_and_content_free(self):
        args = {'operation': 'timing', 'request': 'inputs/timing.json'}
        payload = {'phase': 'review', 'wait': 'reviewer', 'elapsed_ms': 512}
        P.write_json(self.root / args['request'], payload)
        B.call(self.root, 'execution_record', args)
        self.view()
        self.view()
        report = B.call(self.root, 'execution_efficiency', {'operation': 'local_metrics'})
        self.assertEqual(report['host_reported_ms'], {'review/reviewer': 512})
        self.assertEqual(report['repeated_delivery_views'], 1)
        self.assertNotIn('Synthetic service', json.dumps(report))
        P.write_json(self.root / args['request'], dict(payload, wait='unknown'), replace=True)
        with self.assertRaises(ValueError):
            B.call(self.root, 'execution_record', args)

    def test_migration_and_enhancement_do_not_adopt_delivery_policy(self):
        for mode in ('migration', 'enhancement'):
            other = self.root.parent / mode
            P.init(other, 'Synthetic baseline', mode, 'dashboard', branding='none')
            self.assertNotIn('delivery_policy', P.load_project(other)[1])
            self.assertNotIn(N.START, (other / 'START_HERE.md').read_text(encoding='utf-8'))
            with self.assertRaises(ValueError):
                B.call(other, 'execution_status', {'view': 'delivery'})

    def test_recovery_of_renamed_output_requires_unchanged_frozen_bytes(self):
        root = self.root.parent / 'alternate'
        P.init(root, 'Synthetic item counts', 'net-new', 'app', branding='none')
        stages = G.Lifecycle(root, P)
        with P.trusted_stage_provider(stages.host):
            output = 'deliverables/app.html'
            path = root / output
            path.write_text('<main>Item counts</main>', encoding='utf-8', newline='\n')
            draft = P.load_project(root)[1]['design_intent_draft']
            spec = P.read_json(root / draft)[0]
            spec['selections'][0].update(candidate_path=output, target={'surface': 'app', 'state': 'local'})
            P.write_json(root / draft, spec, replace=True)
            G.refresh_request_review(root, P)
            stages.through()
            selection = P.intent_helper().load_selected(root)
            self.assertTrue(N.select_intent(root, P, {'spec': selection['spec_file']['path']})['reused'])
            workflow = P.routing_helper('delivery_workflow')
            workflow.freeze(root, {'artifacts': [output], 'context': ['contracts/execution.json'],
                                   'builders': ['synthetic-builder']})
            version = P.stage_status(root)
            source = 'deliverables/other.html'
            request = {'source': source, 'candidate_sha256': version['candidate_sha256'], 'surface': 'app'}
            path.rename(root / source)
            before = (root / 'stage-gates.json').read_bytes()
            with self.assertRaises(ValueError):
                N.recover_path(root, P, dict(request, candidate_sha256='0' * 64))
            self.assertEqual(N.recover_path(root, P, request)['status'], 'restored')
            self.assertEqual(path.read_bytes(), (root / source).read_bytes())
            self.assertEqual((root / 'stage-gates.json').read_bytes(), before)
            with self.assertRaises(ValueError):
                N.recover_path(root, P, request)
