"""Synthetic migration evidence. No browser, third-party renderer, account or network."""
import copy
import importlib.util
from pathlib import Path
from runpy import run_path
import struct
import tempfile
import unittest
import zlib


path = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/migration_fidelity.py'
spec = importlib.util.spec_from_file_location('migration_exports_fixture', path)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
P = M.P
X = M._module('dashboard_exports')


def png(blank):
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    row = bytes([0, 0, 255] + ([255] * 6 if blank else [12, 255] * 3))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 8, 8, 8, 0, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(row * 8)) + chunk(b'IEND', b''))


class ExportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / 'project'
        P.init(self.root, 'Weekly totals', 'migration', 'dashboard', 'none',
               migration_treatment='preserve', source_platform='tableau')
        self.frozen = 'a' * 64
        self.save('source.txt', b'Synthetic weekly totals')
        self.save('target.txt', b'Synthetic on-screen result')
        self.case = dict(id='west', controls=[], action='Open', persona='reader', state={}, outputs={'total': 12},
                         context={'timezone': 'UTC', 'data_watermark': 'week-8'}, evidence=['source.txt'])
        self.plan = dict(document_id='summary', page='main', placements={'tile': 'total'}, cases=['west'])
        view = dict(id='weekly', title='Total', layout='One chart', components=['total'],
                    controls=[], evidence=['source.txt'])
        self.base = dict(schema_version=1, source_evidence=['source.txt'], views=[view], controls=[],
                         no_controls_evidence=['source.txt'], cases=[self.case], deviations=[],
                         dashboard_exports={'weekly': self.plan})
        self.observed = dict(schema_version=1, candidate_sha256=self.frozen, controls=[],
                             cases=[dict(id='west', persona='reader', state={}, outputs={'total': 12},
                                         context=self.case['context'], evidence=['target.txt'])])
        self.artifacts = None
        self.iteration = 'b' * 64
        self.reviewer = 'reviewer'

    def save(self, path, data):
        f = self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        raw = data if type(data) is bytes else P.canonical(data)
        f.write_bytes(raw)
        return {'path': path, 'bytes': len(raw), 'sha256': P.digest(raw)}

    def choose(self, value, status='confirmed', turn='answer'):
        item = dict(id='dashboard_delivery', status=status, value=value, ref=turn)
        if turn != 'answer':
            item['reason'] = 'Revised delivery'
        P.interview(self.root, dict(revision=P.interview(self.root)['revision'], items=[item]))

    def prepare(self, channels='png', kind='bar', unchanged=False, freeze=False):
        self.choose(channels)
        project = P.load_project(self.root)[1]
        target = dict(document_id='summary', draft_id='draft', principal_id='reader', model_id='model',
                      base_url='https://example.invalid')
        chart = dict(type='query', name='Total', topicName='weekly', query={'fields': ['weekly.total']},
                     visConfig={'chartType': kind})
        page = dict(type='page', instanceKey='main', children=[dict(instanceKey='tile', referenceKey='1')])
        before = dict(name='Original', containers=[page],
                      queryPresentations={'data': {'1': chart if unchanged else dict(chart, name='Previous')},
                                          'order': ['1']})
        payload = {'name': 'Summary', 'queryPresentations': {'data': {'1': chart}}}
        pin = self.save('payload.json', payload)
        self.artifacts = [self.save('evidence/artifact-1.bin', payload)]
        ownership = dict(query_keys=['1'], control_ids=[], container_keys=[], settings=[],
                         metadata=['name'], tab_order=False, control_order=False)
        if freeze:
            candidate = P.stage_record(self.root, dict(stage='candidate', iteration_id='one', builders=['builder'],
                                                       artifacts=[p['path'] for p in self.artifacts]))
            self.frozen = candidate['candidate_sha256']
            self.observed['candidate_sha256'] = self.frozen
            self.iteration = candidate['candidate']['event_sha256']
        binding = dict(project_id=project['id'], candidate_sha256=self.frozen, content_sha256=pin['sha256'],
                       iteration_sha256=self.iteration)
        candidate = dict(contract=X._native()['CONTRACT'], target=target, pins={'payload_file': pin}, payload=payload,
                         before={'state': before}, ownership=ownership, engagement=binding,
                         dashboard_delivery=P.migration_export_channels(self.root, project),
                         expected_state=X._native()['expected_state'](before, payload, ownership))
        self.native_id = P.digest(P.canonical(candidate))
        self.candidate = dict(candidate, candidate_sha256=self.native_id)
        self.save('.omni-native/candidates/' + self.native_id + '.json', self.candidate)

    def supply(self, channel='png', blank=False):
        scheduled = channel.startswith('scheduled_')
        fmt = channel.removeprefix('scheduled_')
        request = dict(format=fmt, containerPages=['main'], filterConfig={})
        state = dict(state_id='west', persona='reader', timezone='UTC', data_watermark='week-8',
                     filters={}, viewport={'width': 8, 'height': 8})
        readback = self.candidate['expected_state']
        receipt = dict(candidate_sha256=self.native_id, target=self.candidate['target'], state=state, request=request,
                       authorization_ref='fixture', readback_sha256=P.digest(P.canonical(readback)))
        if scheduled:
            directory = 'evidence/' + channel + '/'
            receipt.update(channel=channel, delivery_id='arrival-' + fmt, schedule_id='weekly',
                           status='delivered', readback=self.save(directory + 'state.json', readback))
        else:
            identity = P.digest(P.canonical(X._native()['export_identity'](receipt)))
            directory = '.omni-native/exports/' + identity + '/'
            receipt.update(export_id=identity, request_pin=self.save(directory + 'request.json', request),
                           state_pin=self.save(directory + 'state.json', state))
            self.save(directory + 'intent.json', receipt)
            receipt.update(status='downloaded', candidate_state_matched=True, job_id='job',
                           status_response=dict(job_id='job', format=fmt, status='complete'))
        raw = png(blank) if fmt == 'png' else b'%PDF-1.6\n% Synthetic signature fixture\n%%EOF'
        receipt['artifact'] = self.save(directory + 'artifact.' + fmt, raw)
        self.mark = dict(plot=[2, 0, 6, 8], marks_visible=True, labels_readable=True, unclipped=True,
                         no_error=True, value=12)
        sheet = dict(number=1, placements={'tile': self.mark})
        if fmt == 'pdf':
            sheet.update(pdf_sha256=receipt['artifact']['sha256'], raster=self.save(directory + 'page.png', png(blank)))
        self.review = dict(artifact_sha256=receipt['artifact']['sha256'], candidate_sha256=self.native_id,
                           reviewer='reviewer', page='main', case_id='west', channel=channel,
                           sheet_count=1, sheets=[sheet])
        self.receipt = receipt
        self.entry = dict(view_id='weekly', case_id='west', channel=channel, receipt=directory + 'receipt.json',
                          review='evidence/' + channel + '-review.json')
        self.save(self.entry['receipt'], receipt)
        self.save(self.entry['review'], self.review)
        self.observed.setdefault('dashboard_exports', []).append(self.entry)

    def result(self):
        self.save('baseline.json', self.base)
        self.observed['baseline_sha256'] = M.baseline(self.root, 'baseline.json')['baseline_sha256']
        self.save('observed.json', self.observed)
        return M.parity(self.root, 'baseline.json', 'observed.json', self.frozen, frozen_artifacts=self.artifacts,
                        iteration_sha256=self.iteration, qa_reviewer=self.reviewer)

    def test_private_journal_requires_a_fresh_file_for_the_same_iteration(self):
        fixture = run_path(str(Path(__file__).with_name('stage_gate_fixture.py')))
        flow = fixture['Lifecycle'](self.root, P)
        self.choose('png')
        flow.through('brief')
        self.save('baseline.json', self.base)
        offer = P.stage_record(self.root, dict(stage='options', migration_treatment='preserve',
                                              evidence={'source_baseline': 'baseline.json'}))
        digest = offer['migration_baseline']['baseline_sha256']
        binding = offer['choice_bindings']['source-baseline']
        flow.host.grants[P.canonical(binding), 'receipt'] = 'fixture-reviewer'

        def source_design(spec, design):
            handoff = design['experience_handoff']
            del handoff['concept_manifest_path']
            handoff['treatment_coverage'] = [dict(requirement_id=key, destination_ids=['main'],
                implementation='Keep the approved visual treatment in the main view.')
                for key in spec['product']['visual_experience']['follow_up']['requirement_ids']]
            handoff.update(schema_version=2, source_baseline_path='baseline.json', source_baseline_sha256=digest,
                           view_coverage=[dict(view_id='weekly', destination_ids=['main'])], control_coverage=[])

        with P.trusted_stage_provider(flow.host):
            P.stage_record(self.root, dict(stage='choice', receipt_ref='receipt', option_id='source-baseline'))
            design = fixture['selected_handoff'](self.root, P, {'evidence': 'baseline.json'}, transform=source_design)
            P.stage_record(self.root, dict(stage='design', resolved=True, evidence={'design': design}))
            self.prepare(freeze=True)
            self.supply()
            self.result()
            request = dict(stage='review', scope='qa', reviewer=self.reviewer, outcome='resolved', basis='source',
                           iteration_sha256=self.iteration, candidate_sha256=self.frozen,
                           evidence=dict(review=flow.evidence('qa'), migration_observations='observed.json'))
            proof = P.stage_record(self.root, request)
            self.assertEqual(proof['migration_parity'], 'matched')
            self.assertEqual(proof['reviews']['qa']['dashboard_delivery'], ['png'])
            self.assertFalse(proof['release_ready'])
            self.save(self.receipt['artifact']['path'], png(True))
            self.assertEqual(P.stage_status(self.root)['migration_parity'], 'stale')

    def test_absent_interactive_and_open_decisions(self):
        del self.base['dashboard_exports']
        self.assertNotIn('dashboard_exports', self.result())
        self.choose('Which delivery?', 'open')
        self.assertEqual(self.result()['status'], 'partial')
        self.choose('interactive', turn='screen')
        self.assertEqual(self.result()['status'], 'matched')
        self.choose('png', turn='download')
        self.assertEqual(self.result()['findings'][0]['kind'], 'dashboard_export_plan_required')

    def test_mixed_destination_covers_only_dashboard_views(self):
        self.prepare()
        self.supply()
        self.base['views'].append(dict(self.base['views'][0], id='detail'))
        with self.assertRaisesRegex(ValueError, 'all_dashboard_views'):
            self.result()
        project = P.load_project(self.root)[1]
        project['surfaces'].append('app')
        self.save('project.json', project)
        P.write_interview(self.root, project)
        self.assertEqual(self.result()['status'], 'matched')

    def test_manual_and_scheduled_files_are_separate_and_never_authorize_release(self):
        self.prepare('interactive,png,pdf,scheduled_png,scheduled_pdf')
        self.supply()
        self.supply('pdf')
        self.assertEqual(len(self.result()['findings']), 2)
        self.supply('scheduled_png')
        self.supply('scheduled_pdf')
        result = self.result()
        self.assertEqual(result['status'], 'matched')
        self.assertEqual(result['dashboard_exports']['checked'], 4)
        self.assertFalse(result['native_verified'] or result['acceptance_authority'])
        self.assertIn(self.receipt['artifact'], result['pins'])
        self.receipt['status'] = 'downloaded'
        self.save(self.entry['receipt'], self.receipt)
        with self.assertRaisesRegex(ValueError, 'scheduled_delivery_required'):
            self.result()

    def test_blank_plot_despite_visible_heading(self):
        self.prepare()
        self.supply(blank=True)
        self.assertEqual(self.result()['findings'][0]['blockers'], ['blank_plot'])

    def test_existing_markdown_requires_proof_and_cannot_be_silently_replaced(self):
        self.prepare(kind='markdown', unchanged=True)
        self.assertEqual(self.result()['status'], 'partial')
        self.supply()
        self.assertEqual(self.result()['status'], 'matched')
        for key in ('unclipped', 'no_error', 'labels_readable', 'marks_visible', 'value'):
            with self.subTest(key=key):
                prior = self.mark[key]
                self.mark[key] = False
                self.save(self.entry['review'], self.review)
                self.assertEqual(self.result()['status'], 'partial')
                self.mark[key] = prior

    def test_new_data_markdown_is_held_before_write_and_in_parity(self):
        self.prepare(kind='markdown')
        self.supply()
        self.assertIn('markdown_chart_requires_review', self.result()['findings'][0]['blockers'])
        adapter = X._native()['DashboardEvidence']
        host = adapter.__new__(adapter)
        host.root = self.root
        with self.assertRaisesRegex(ValueError, 'markdown_chart_requires_review'):
            host._dashboard_delivery(self.candidate)
        host.surface = 'app'
        self.assertIsNone(host._dashboard_delivery(self.candidate))

    def test_receipt_state_frozen_payload_and_file_are_bound(self):
        self.prepare()
        self.supply()
        for key, new in [('persona', 'other'), ('filters', {'zone': 'south'}), ('data_watermark', 'week-7'),
                         ('timezone', 'other')]:
            changed = copy.deepcopy(self.receipt)
            changed['state'][key] = new
            self.save(self.entry['receipt'], changed)
            with self.assertRaisesRegex(ValueError, 'case_context'):
                self.result()
        self.save(self.entry['receipt'], self.receipt)
        self.save(self.receipt['artifact']['path'], png(True))
        with self.assertRaisesRegex(ValueError, 'changed_file'):
            self.result()
        self.artifacts = []
        with self.assertRaisesRegex(ValueError, 'payload_outside_freeze'):
            self.result()

    def test_identical_bytes_do_not_carry_review_to_another_iteration_or_reviewer(self):
        self.prepare()
        self.supply()
        self.reviewer = 'different'
        with self.assertRaisesRegex(ValueError, 'qa_reviewer_changed'):
            self.result()
        self.reviewer = 'reviewer'
        self.iteration = 'c' * 64
        with self.assertRaisesRegex(ValueError, 'stale_iteration'):
            self.result()

    def test_pdf_requires_matching_raster_and_every_sheet(self):
        self.prepare('pdf')
        self.supply('pdf')
        self.review['sheet_count'] = 2
        self.save(self.entry['review'], self.review)
        with self.assertRaisesRegex(ValueError, 'review_binding'):
            self.result()
        self.review['sheet_count'] = 1
        self.save(self.entry['review'], self.review)
        self.save(self.review['sheets'][0]['raster']['path'], png(True))
        with self.assertRaisesRegex(ValueError, 'changed_file'):
            self.result()

    def test_retained_visual_build_and_payload_are_bound_to_original_names(self):
        history = 'evidence/candidate-history/one/'
        payload = self.save('payload.json', {'name': 'Weekly'})
        build = self.save('payload.build.json', dict(schema_version='dashboard-native-build.v1',
                                                     dashboard_id='summary', pins={'payload': payload}))
        manifest = dict(kind='analyst_candidate', retained={}, artifacts={})
        artifacts = []
        for index, original in enumerate((payload, build)):
            name = original['path']
            retained = history + 'artifact-' + str(index) + '.bin'
            manifest['retained'][name] = retained
            manifest['artifacts'][name] = original['sha256']
            artifacts.append(self.save(retained, (self.root / name).read_bytes()))
        artifacts.append(self.save(history + 'candidate.json', manifest))
        with M.G._root_fd(self.root, P) as (_, fd):
            self.assertEqual(set(M.frozen_visual_builds(fd, artifacts, delivery=True)), {'summary'})
            self.save(history + 'artifact-1.bin', {})
            with self.assertRaisesRegex(ValueError, 'invalid_retained_artifact'):
                M.frozen_visual_builds(fd, artifacts, delivery=True)

    def test_no_duplicate_or_missing_placement(self):
        self.prepare()
        self.supply()
        self.observed['dashboard_exports'].append(self.entry)
        with self.assertRaisesRegex(ValueError, 'duplicate_review'):
            self.result()
        self.observed['dashboard_exports'].pop()
        self.review['sheets'][0]['placements'] = {}
        self.save(self.entry['review'], self.review)
        with self.assertRaisesRegex(ValueError, 'sheet_coverage'):
            self.result()
