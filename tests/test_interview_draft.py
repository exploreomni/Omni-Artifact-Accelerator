"""Offline, explicit interview saves, cold resumes and single-owner adoption."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'omni-artifact-accelerator' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import interview_draft as draft
import analyst_project as workflow


def item(key, value, status='confirmed', ref='turn-1'):
    return dict(id=key, value=value, status=status, ref=ref)


class InterviewDraftTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.folder = self.base / 'Early answers'
        self.summary = self.folder / 'decisions.md'
        self.project = self.base / 'Real project'
        self.brief = item('brief', 'Help store leads prioritize recounts')
        self.pending = item('destination', 'How will people use the results?', 'open')

    def cli(self, action, document=None, expected=0):
        call = subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPTS / 'interview_draft.py'),
                               action, '--folder', str(self.folder)], cwd=self.base, capture_output=True,
                              input=json.dumps(document).encode() if document is not None else b'')
        self.assertEqual(call.returncode, expected, call.stderr)
        return json.loads(call.stderr if expected else call.stdout)

    def test_cold_resume_without_choosing_a_workflow(self):
        view = self.cli('save', {'items': [self.brief, self.pending]})
        self.assertEqual(self.cli('resume'), view)
        self.assertEqual(view['questions'], [self.pending['value']])
        self.assertIsNone(view['coordinator'])
        self.assertFalse(view['authorizes_write'] or view['authorizes_read'] or view['agents_dispatched'])
        text = self.summary.read_text(encoding='utf-8').lower()
        for word in ('dashboard', 'migration', 'workbook', 'looker', 'lightdash', 'sigma', 'tableau'):
            self.assertNotIn(word, text)
        self.assertFalse(any((self.folder / file).exists() for file in ('project.json', 'state.json')))

    def test_corrections_and_wrong_revision(self):
        view = self.cli('save', {'items': [self.brief, self.pending]})
        request = dict(revision=view['revision'], items=[item('destination', 'report', ref='turn-2')])
        updated = self.cli('update', request)
        self.assertEqual(updated['questions'], [])
        self.cli('update', dict(request, items=[item('destination', 'app')]), 2)
        self.cli('update', dict(revision=updated['revision'], items=[self.pending]), 2)
        self.assertEqual(self.cli('resume'), updated)

    def test_secrets_and_invalid_choices_leave_no_project(self):
        for row in [item('goal', 'token=example'), item('audience', 'https://example.invalid'),
                    item('source_platform', 'Probably Power BI'), item('work_type', 'unsure'),
                    item('authorizes_write', 'true')]:
            self.cli('save', dict(items=[self.brief, row]), 2)
            self.assertFalse(self.folder.exists())

    def test_cannot_overwrite_unrelated_content(self):
        self.folder.mkdir()
        self.summary.write_text('My original notes')
        self.cli('save', dict(items=[self.brief]), 2)
        self.cli('resume', expected=2)
        self.assertEqual(list(self.folder.iterdir()), [self.summary])

    def test_review_summary_changes_and_detect_damaged_records(self):
        view = self.cli('save', dict(items=[self.brief]))
        self.summary.write_text('Choose another tool')
        self.cli('resume', expected=2)
        self.assertEqual(self.cli('refresh'), view)
        record = self.folder / 'interview.json'
        record.write_bytes(record.read_bytes().replace(b'recounts', b'larger scope'))
        self.cli('refresh', expected=2)
        self.assertNotIn('larger scope', self.summary.read_text())

    def test_pending_destination_and_stale_handoff_cannot_start_work(self):
        view = draft.save(self.folder, dict(items=[self.brief, self.pending, item('work_type', 'net-new')]))
        choices = dict(work_type='net-new', destination='app')
        for rev in [view['revision'], 'stale']:
            with self.assertRaises(ValueError):
                with draft.transfer(self.folder, rev, self.project, 'oaa', choices):
                    self.fail('unconfirmed transfer')
        self.assertEqual(draft.resume(self.folder), view)
        self.assertRaises(ValueError, draft.notes.handoff, json.loads((self.folder / 'interview.json').read_bytes()))
        into = self.base / 'migration'
        answers = [self.brief, item('work_type', 'migration'), item('source_platform', 'Power BI'),
                   item('treatment', 'preserve'), item('destination', 'report')]
        current = draft.save(into, dict(items=answers))
        native = dict(work_type='migration', source_platform='powerbi', treatment='preserve', destination='report')
        for field, wrong in [('source_platform', 'tableau'), ('treatment', 'redesign'), ('destination', 'app')]:
            with self.assertRaises(ValueError):
                with draft.transfer(into, current['revision'], self.project, 'oaa', {**native, field: wrong}):
                    self.fail('conflicting transfer')
        self.assertEqual(draft.resume(into), current)

    def test_failure_before_creation_keeps_interview_editable(self):
        view = draft.save(self.folder, dict(items=[self.brief, item('work_type', 'refactor')]))
        with self.assertRaisesRegex(ValueError, 'cancelled'):
            with draft.transfer(self.folder, view['revision'], self.project, 'dma', dict(work_type='refactor')):
                raise ValueError('cancelled')
        self.assertEqual(draft.resume(self.folder), view)

    def test_adopt_once_and_resume_with_the_chosen_owner(self):
        changes = [self.brief, item('goal', 'Decide what to count'), item('work_type', 'net-new'),
                   item('change', 'Explore alternatives', 'proposed'), item('constraints', 'Which calendar?', 'open')]
        owner = 'oaa'
        choices = dict(work_type='net-new', destination='report')
        view = self.cli('save', dict(items=changes + [item('destination', 'report')]))
        flags = dict(from_interview=self.folder, interview_revision=view['revision'])
        # Simulate a checkout beside the private output without writing into the real checkout.
        with patch.object(workflow, 'routing_helper', wraps=workflow.routing_helper) as loader:
            original = loader._mock_wraps
            class Checkout:
                def source_root(inner):
                    return self.base / 'checkout'
            (self.base / 'checkout').mkdir()
            (self.base / 'checkout/package.json').write_text('{}')
            loader.side_effect = lambda name: Checkout() if name == 'delivery_workflow' else original(name)
            with self.assertRaises(ValueError):
                workflow.init(self.project, 'Inventory', 'net-new', 'app', **flags)
            workflow.init(self.project, 'Inventory', 'net-new', 'report', **flags)
        saved = workflow.plan(self.project)['interview']
        state = workflow.load_project(self.project)[1]
        self.assertEqual(state['open_questions'], ['Which calendar?'])
        packet = workflow.interview_context(self.project, state, 'qa-analyst')
        corrected = workflow.interview(self.project, dict(revision=saved['revision'],
                                       items=[item('constraints', 'Fiscal calendar', ref='turn-4')]))
        self.assertFalse(corrected['questions'])
        self.assertFalse(workflow.load_project(self.project)[1]['open_questions'])
        self.assertEqual(saved['coordinator'], owner)
        self.assertIn(self.brief['value'], (self.project / 'decisions.md').read_text(encoding='utf-8'))
        self.assertEqual(saved['questions'][0], 'Which calendar?')
        self.assertIn('Decide what to count', json.dumps(packet))
        self.assertNotIn('Explore alternatives', json.dumps(packet))
        self.assertNotIn('Which calendar?', json.dumps(packet))
        self.assertFalse(packet['authorizes_write'])
        link = self.cli('resume')
        self.assertEqual((link['status'], link['coordinator'], link['project']),
                         ('continued', owner, str(self.project)))
        self.cli('update', dict(revision=view['revision'], items=[self.brief]), 2)
        with self.assertRaises(ValueError):
            with draft.transfer(self.folder, view['revision'], self.base / 'second', owner, choices):
                self.fail('duplicate transfer')
