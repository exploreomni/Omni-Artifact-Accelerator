"""Independent synthetic parent and signed-in host. No command, network or actual approval."""
from copy import deepcopy
import importlib.util
from pathlib import Path
from runpy import run_path
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location('open_main', HERE.parent / 'skills/omni-bi-engineer/scripts/omni_draft_open.py')
opener = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(opener)
P, digest = opener.P, opener.digest
private_project = run_path(str(HERE / 'private_project.py'))['private_project']
target = dict(base_url='https://analytics.invalid', profile='personal', document_id='summary', model_id='model',
              principal_id='analyst', branch_id=None)
path = '/api/v2/documents/summary'
draft = path + '/draft/one'


class Service:
    def __init__(self, surface):
        self.parent = dict(modelId='model', workbookModelId='book', queryPresentations=dict(data={}, order=[]))
        if surface == 'app':
            self.parent['app'] = dict(url=path + '/app')
        else:
            self.parent['containers'] = []
        self.app = dict(html='<main>Summary</main>', settings={})
        self.target = None
        self.drafts = []
        self.requests, self.approvals, self.sent = [], [], []
        self.fault = None

    def verify_choice(self, *args):
        raise AssertionError('separate fixture for choice')

    def qualify_execution(self, policy):
        assert policy['scope']['operation'] == 'open_draft'
        return dict(qualified=True, binding_sha256=digest(policy), executable_sha256=digest('runtime'))

    def authorize(self, binding):
        self.approvals.append(binding)
        if self.fault == 'late_edit':
            self.parent['name'] = 'Another edit'
        if self.fault == 'late_draft':
            self.drafts.append({})
        return dict(authorized=self.fault != 'denied', binding_sha256=digest(binding), reference='local-approval')

    def execute_bounded(self, request, payload):
        route = request['url'].removeprefix(target['base_url'])
        self.requests.append((request['method'], route))
        status = 200
        if request['method'] == 'GET':
            assert payload is None and request['approval'] is None
            if self.fault == 'lost_read' and route == draft:
                raise TimeoutError()
            who = dict(keyScope='user', user=dict(membershipId='other' if self.fault == 'identity' else 'analyst'))
            result = {'/api/v1/whoami?modelId=model': who, path: self.parent,
                      '/api/v1/documents/summary/drafts': self.drafts, draft: self.target,
                      path + '/app': self.app, draft + '/app': self.app}[route]
        else:
            self.sent.append((request['method'], route, payload))
            assert request['approval']['binding_sha256'] == digest(self.approvals[-1])
            if self.fault == 'conflict':
                status, result = 409, {}
            else:
                self.target = dict(self.parent, draftOf=dict(identifier='summary'), workbookModelId='draft-book')
                if 'app' in self.target:
                    self.target['app'] = dict(url=draft + '/app')
                self.drafts.append(dict(identifier='one', publishedIdentifier='summary', status='active',
                                        draftOutOfDate=False, branch=None, workbookModelId='draft-book'))
                if self.fault == 'lost':
                    raise TimeoutError()
                if self.fault == 'edited':
                    self.target['name'] = 'Other editor'
                result = dict(identifier='summary', draftIdentifier='one')
        return dict(status=status, headers={}, stdout=opener.native.encoded(result), stderr_bytes=0, cleanup_verified=True,
                    executable_sha256=request['executable_sha256'], binding_sha256=digest(request))


class Open(unittest.TestCase):
    def start(self, surface='dashboard', *, real=False):
        self.surface = surface
        self.host = Service(surface)
        self.pin = digest(self.host.parent)
        self.root = private_project(self) / 'project'
        P.init(self.root, 'Summary', 'net-new', surface, 'none')
        if real:
            return
        self.candidate = digest('candidate')
        self.gate = dict(required=True, choice_authenticated=True, selection_policy='host-verified-v1', findings=[],
                         candidate_sha256=self.candidate, candidate=dict(builders=['author']), tail_sha256=digest('stage'),
                         reviews=dict(security=dict(outcome='resolved', reviewer='reviewer')))
        self.enterContext(patch.object(P, 'stage_require', return_value=self.gate))

    def open(self, **changes):
        return opener.open_draft(self.root, dict(target, **changes), self.surface, self.host,
                                 expected_parent_sha256=self.pin, candidate_sha256=self.candidate)

    def test_main_only_unchanged_parent_and_no_duplicate_submission(self):
        for surface in ('app', 'dashboard'):
            self.start(surface)
            self.assertEqual(self.open(), dict(status='opened', draft_id='one'))
            self.assertEqual(self.open(), dict(status='recovered', draft_id='one'))
            self.assertEqual(self.host.sent, [('PATCH', path + '/draft', b'{"modelId":"model","workbookModelId":"book"}')])
            self.assertEqual(len(self.host.approvals), 1)
            self.assertEqual(self.host.approvals[0]['candidate_sha256'], self.candidate)

    def test_app_can_open_unchanged_workbook_but_cannot_convert_a_dashboard(self):
        self.start('app')
        self.host.parent.pop('app')
        self.pin = digest(self.host.parent)
        self.assertEqual(self.open()['status'], 'opened')
        self.assertNotIn('app', self.host.target)
        self.start('dashboard')
        self.surface = 'app'
        self.assertEqual(self.open()['status'], 'blocked')
        self.assertFalse(self.host.sent)

    def test_existing_draft_or_drift_and_denial_prevent_writes(self):
        for fault in ('late_edit', 'late_draft', 'identity', 'denied', 'initial'):
            self.start()
            self.host.fault = fault
            if fault == 'initial':
                self.host.drafts.append(dict(identifier='existing'))
            expected = 'conflict' if fault in ('initial', 'late_draft') else 'blocked'
            self.assertEqual(self.open(), dict(status=expected))
            self.assertFalse(self.host.sent)

    def test_conflict_unknown_result_and_intervening_edit_hold(self):
        for fault in ('conflict', 'lost', 'edited'):
            self.start()
            self.host.fault = fault
            expected = dict(status='conflict' if fault == 'conflict' else 'outcome_unknown')
            self.assertEqual(self.open(), expected)
            self.assertEqual(self.open(), expected)
            self.assertEqual(len(self.host.sent), 1)

    def test_reconcile_after_readback_interruption_only_from_recorded_id(self):
        self.start('app')
        self.host.fault = 'lost_read'
        self.assertEqual(self.open(), dict(status='outcome_unknown'))
        self.host.fault = None
        self.assertEqual(self.open(), dict(status='recovered', draft_id='one'))
        self.host.drafts[0]['identifier'] = 'different'
        self.assertEqual(self.open(), dict(status='outcome_unknown'))
        self.assertEqual(len(self.host.sent), 1)

    def test_bad_inputs_or_unverified_choice_never_reach_host(self):
        self.start()
        for invalid in (dict(branch_id='side'), dict(draft_id='other'), dict(document_id='../other'),
                        dict(base_url='https://analytics.invalid/other')):
            self.assertEqual(self.open(**invalid), dict(status='blocked'))
        self.gate['choice_authenticated'] = False
        self.assertEqual(self.open(), dict(status='blocked'))
        self.gate['choice_authenticated'] = True
        self.gate['reviews'].clear()
        self.assertEqual(self.open(), dict(status='blocked'))
        self.assertFalse(self.host.requests)

    def test_real_stage_and_candidate_are_required_for_opening(self):
        self.start('dashboard', real=True)
        life = run_path(str(HERE / 'stage_gate_fixture.py'))['Lifecycle'](self.root, P)
        self.host.verify_choice = life.host.verify_choice
        with P.trusted_stage_provider(life.host):
            life.through()
            (self.root / 'deliverables/draft.json').write_bytes(b'{}')
            candidate = P.stage_record(self.root, dict(stage='candidate', iteration_id='one', builders=['author'],
                                                        artifacts=['deliverables/draft.json']))
            self.candidate = candidate['candidate_sha256']
            self.assertEqual(self.open(), dict(status='blocked'))
            life.reviews()
        self.assertEqual(self.open(), dict(status='opened', draft_id='one'))
        self.assertEqual(len(self.host.sent), 1)
