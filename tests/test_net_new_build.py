"""Synthetic net-new freezes. No native writes, script execution or dependency loading."""
from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


G = load('net_new_stages', 'tests/stage_gate_fixture.py')
W = load('net_new_workflow', 'skills/omni-artifact-accelerator/scripts/delivery_workflow.py')
P = W.P
I = P.routing_helper('incremental_review')


class BuildTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'engagement'
        P.init(self.root, 'Fictional inventory', 'net-new', 'app', branding='none')
        self.gates = G.Lifecycle(self.root, P)
        provider = P.trusted_stage_provider(self.gates.host)
        provider.__enter__()
        self.addCleanup(provider.__exit__, None, None, None)
        self.html = 'deliverables/app.html'
        self.css = 'deliverables/theme.css'
        self.request = {'builders': ['fixture-builder'], 'artifacts': [self.html, self.css],
                        'supporting_artifacts': [self.css], 'context': ['contracts/execution.json']}
        self.write(self.html, '<main>Synthetic inventory</main>')
        self.write(self.css, '.label { color: #334455; }')

    def write(self, name, text):
        (self.root / name).write_text(text, encoding='utf-8', newline='\n')

    def test_automatic_iteration_and_exact_retry_preserve_journal(self):
        self.gates.through()
        first = W.freeze(self.root, self.request)
        self.assertEqual(first['iteration_id'], 'iteration-1')
        self.assertFalse(first['reused'])
        journal = self.root / self.gates.S.JOURNAL
        saved = journal.read_bytes()
        same = W.freeze(self.root, self.request)
        self.assertTrue(same['reused'])
        self.assertFalse(same['publication_authorized'])
        self.assertEqual(first['path'], same['path'])
        self.assertEqual(saved, journal.read_bytes())
        for changed in ({'builders': ['different']}, {'context': ['inputs/brief.txt']}):
            with self.assertRaisesRegex(ValueError, 'iteration_reviews_required'):
                W.freeze(self.root, {**self.request, **changed})
        self.gates.reviews()
        reviewed = journal.read_bytes()
        self.assertTrue(W.freeze(self.root, self.request)['reused'])
        self.assertEqual(reviewed, journal.read_bytes())
        self.write(self.css, '.label { color: #ddeeff; }')
        updated = W.freeze(self.root, self.request)
        self.assertEqual(updated['iteration_id'], 'iteration-2')
        self.assertEqual(updated['first'], first['first'])
        self.assertFalse(P.stage_status(self.root)['release_ready'])

    def test_script_and_navigation_checks_bind_all_bytes(self):
        self.gates.through()
        self.write(self.html, '<script>const sample = 1;</script>')
        before = (self.root / self.gates.S.JOURNAL).read_bytes()
        bridge = P.routing_helper('execution_bridge')
        request = 'inputs/freeze.json'
        P.write_json(self.root / request, self.request)
        result = bridge.call(self.root, 'execution_lifecycle', {'operation': 'freeze', 'request': request})
        self.assertEqual(result['reason_code'], 'app_checker_pending')
        resumed = P.routing_helper('execution_bridge').call(self.root, 'execution_status',
                                                            {'view': 'delivery', 'action': 'freeze'})
        self.assertEqual(resumed['next_action'], 'app_checker_pending')
        self.assertFalse(resumed['operation_available'])
        self.assertFalse(resumed['prompt_again'])
        P.write_json(self.root / 'inputs/resume.json', {'state_digest': resumed['state_digest'],
                                                      'reason': 'resume_requested'})
        bridge.call(self.root, 'execution_record', {'operation': 'delivery_wait', 'request': 'inputs/resume.json'})
        with self.assertRaisesRegex(ValueError, 'invalid candidate request'):
            W.freeze(self.root, {**self.request, 'checker': 'submitted'})
        def check(binding):
            return {'binding_sha256': P.digest(P.canonical(binding)), 'syntax': 'passed', 'navigation': 'reviewed'}
        for update, code in (({'binding_sha256': '0' * 64}, 'app_checker_pending'),
                             ({'syntax': 'failed'}, 'app_syntax_invalid'),
                             ({'navigation': 'blocked'}, 'app_navigation_unreviewed')):
            result = W.freeze(self.root, self.request, checker=lambda b: {**check(b), **update})
            self.assertEqual(result['reason_code'], code)
            self.assertFalse(result['frozen'])
        self.assertEqual(before, (self.root / self.gates.S.JOURNAL).read_bytes())
        self.gates.host.check_app_source = check
        self.assertEqual(W.freeze(self.root, self.request)['status'], 'frozen')

    def test_observation_only_colour_sheet_requires_four_review_scopes(self):
        I.adopt(self.root, {'mode': 'observe', 'expected_tail_sha256': P.stage_status(self.root)['tail_sha256'],
                            'evidence': {'policy_decision': self.gates.evidence('observe')}}, P=P, provider=self.gates.host)
        self.gates.through()
        at = datetime.now(timezone.utc) - timedelta(minutes=1)
        fresh = {'mode': 'until', 'checked_at': at.isoformat(), 'expires_at': (at + timedelta(hours=1)).isoformat()}
        fixed = {**fresh, 'mode': 'immutable', 'expires_at': None}
        rows = [{'id': name, 'kind': 'artifact', 'path': path, 'scopes': sorted(I.SCOPES), 'freshness': fixed}
                for name, path in (('page', self.html), ('style', self.css))]
        for kind in sorted(I.REQUIRED_KINDS):
            rows.append({'id': kind, 'kind': kind, 'path': self.gates.evidence(kind),
                         'scopes': sorted(I.SCOPES), 'freshness': fresh})

        def freeze(ordinal):
            path = 'inputs/review-' + ordinal + '.json'
            P.write_json(self.root / path, I.manifest_template(self.root, {'dependencies': rows}, P=P))
            return W.freeze(self.root, {**self.request, 'review_manifest': path})['presentation_shadow']

        self.assertEqual(freeze('one')['suggestion'], 'full_review')
        self.gates.reviews()
        self.write(self.css, '.label { color: #223344; }')
        shadow = freeze('two')
        self.assertEqual(shadow['suggestion'], 'one_coordinated_round')
        self.assertEqual(set(shadow['scopes']), set(I.SCOPES))
        self.assertFalse(shadow['enforced'])
        self.assertFalse(P.stage_status(self.root)['release_ready'])
        self.assertEqual(I.impact(self.root, P=P, provider=self.gates.host)['presentation_shadow'], shadow)
        self.gates.reviews()
        self.write(self.css, '.label { display: none; }')
        self.assertEqual(freeze('three')['suggestion'], 'full_review')
