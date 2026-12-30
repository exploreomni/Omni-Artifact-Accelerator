"""Synthetic AI/BI presentation observations. No account or user data."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / 'skills/omni-artifact-accelerator/scripts'


def load(folder, name):
    spec = importlib.util.spec_from_file_location(name, folder / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


visual = load(SCRIPTS, 'databricks_aibi_visual')
cases = load(SCRIPTS, 'databricks_aibi_cases')
sample = load(TESTS, 'test_databricks_aibi_content')
digest = sample.digest


def sample_visual(asset, case, requirements, target=False):
    """Create a synthetic full-page observation for the offline rehearsal."""
    if case['role'] in ('denied', 'missing_attribute'):
        return dict(state='denied', exports={})
    pages = {p['id']: dict(navigation=digest(['nav', p['id']]), layout=digest(['page', p['id']]))
             for p in asset['pages']}
    controls = deepcopy(requirements['controls'])
    placements = {}
    for item in asset['placements']:
        pid = item['id']
        if target and pid in requirements['excluded']:
            continue
        row = requirements['rows'].get(pid)
        if row:
            state = 'data' if row['has_rows'] else 'empty'
        else:
            state = 'control' if item['control'] else 'text'
        applied = {cid: c['values_sha256'] for cid, c in controls.items() if pid in c['affected']}
        placements[pid] = dict(page_id=item['page_id'], state=state, applied=applied,
                               plotted_sha256=row['plotted_sha256'] if row else None,
                               labels=digest([pid, 'labels']), legend=digest([pid, 'legend']),
                               layout=digest([pid, 'layout']), formatting=digest([pid, 'format']),
                               interactions=digest([pid, 'actions']), readable=True, clipped=False, blank=False)
    return dict(pages=pages, controls=controls, placements=placements, exports={})


class VisualTests(unittest.TestCase):
    def setUp(self):
        self.asset, = sample.sample_inventory()['assets']
        self.chart, self.filter, self.note, self.fixed = [p['id'] for p in self.asset['placements']]
        self.case = dict(role='allowed', state='change', control_id=self.filter, kind='field')
        self.required = dict(
            controls={self.filter: dict(affected=[self.chart], values_sha256=digest(['West']))},
            rows={pid: dict(has_rows=True, plotted_sha256=digest([pid, 'values'])) for pid in (self.chart, self.fixed)},
            excluded=[], exports=[])
        self.views()

    def views(self):
        self.left = sample_visual(self.asset, self.case, self.required)
        self.right = sample_visual(self.asset, self.case, self.required, target=True)

    def compare(self):
        return visual.compare(self.left, self.right, self.asset, self.case, self.required)

    def compare_floats(self, baseline, state='default', chart=0.251, fixed=0.251, stale_plot=False):
        case = dict(self.case, state=state)
        if state == 'default':
            case.update(kind='none', control_id=None)
        meta = dict(columns=[dict(name='id', type='integer', unit='key'),
                             dict(name='rate', type='float', unit='ratio', tolerance='0.001')],
                    limit=None, refreshed_at='2026-01-01T00:00:00Z', subject='reader',
                    masks=[], hidden=[], drill=[], download=[])
        rule = dict(meta, role='allowed', keys=['id'], expected_keys=[[1]])
        expected = {self.chart: rule, self.fixed: rule}
        selection = dict(default=[], change=['West'], affected=[self.chart], required=False)
        policy = dict(controls={self.filter: selection}, interactions=[], expectations={digest(case): expected})
        pair = []
        for rates in ((0.25, 0.25), (chart, fixed)):
            rows = {key: [[1, rate]] for key, rate in zip((self.chart, self.fixed), rates)}
            plots = {key: dict(has_rows=True, plotted_sha256=digest(values)) for key, values in rows.items()}
            requirements = dict(self.required, rows=plots, controls=cases._filters(policy, case))
            observed = {key: dict(meta, rows=values, complete=True, subtotals=[], totals=[])
                        for key, values in rows.items()}
            pair.append(dict(results=observed, visual=sample_visual(self.asset, case, requirements)))
        if stale_plot:
            pair[1]['visual']['placements'][self.chart]['plotted_sha256'] = digest([[1, 0.25]])
        return cases.compare(self.asset, policy, case, pair, [], baseline, None)

    def test_float_tolerance_preserves_each_systems_own_plot_requirement(self):
        self.assertEqual(self.compare_floats({}), [])
        self.assertEqual(self.compare_floats({}, stale_plot=True), ['plot_difference'])
        self.assertEqual(self.compare_floats({}, chart=0.252), ['row_difference'])

    def test_unchanged_and_reset_states_verify_both_systems_against_their_own_defaults(self):
        baseline = {}
        self.assertEqual(self.compare_floats(baseline), [])
        self.assertEqual(self.compare_floats(baseline, 'change', chart=0.2505), [])
        self.assertEqual(self.compare_floats(baseline, 'change', fixed=0.2505), ['control_difference'])
        self.assertEqual(self.compare_floats(baseline, 'reset', chart=0.2505), ['control_difference'])
        self.assertEqual(self.compare_floats(baseline, 'reset'), [])

    def test_each_visible_item_and_page_has_proof(self):
        self.assertEqual(self.compare(), [])
        for key in ('labels', 'legend', 'layout', 'formatting', 'interactions'):
            with self.subTest(key=key):
                self.views()
                self.right['placements'][self.chart][key] = digest('different')
                self.assertEqual(self.compare(), [key + '_difference'])
        self.views()
        self.right['pages']['detail']['navigation'] = digest('changed')
        self.assertEqual(self.compare(), ['navigation_difference'])
        for key, value in [('pages', 'detail'), ('placements', self.fixed), ('controls', self.filter)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.views()
                del self.right[key][value]
                self.compare()

    def test_shared_plot_error_and_unreadable_visual_are_not_matches(self):
        for key, value in [('clipped', True), ('blank', True), ('readable', False)]:
            self.views()
            for view in (self.left, self.right):
                view['placements'][self.chart][key] = value
            self.assertEqual(self.compare(), ['visibility_difference'])
        self.views()
        for view in (self.left, self.right):
            view['placements'][self.chart]['plotted_sha256'] = digest('other')
        self.assertEqual(self.compare(), ['plot_difference'])

    def test_control_scope_values_and_parameter_binding(self):
        for view in (self.left, self.right):
            view['controls'][self.filter]['values_sha256'] = digest(['East'])
        self.assertEqual(self.compare(), ['control_difference'])
        self.views()
        self.right['placements'][self.fixed]['applied'] = deepcopy(self.left['placements'][self.chart]['applied'])
        self.assertEqual(self.compare(), ['control_difference'])
        self.required['controls'][self.filter]['affected'].append(self.fixed)
        self.views()
        with self.assertRaisesRegex(ValueError, 'outside_page'):
            self.compare()
        control = self.asset['placements'][1]['control']
        control['scope'] = 'global'
        self.assertEqual(self.compare(), [])
        self.case['kind'] = 'parameter'
        with self.assertRaisesRegex(ValueError, 'control_kind'):
            self.compare()
        control['bindings'][0]['type'] = 'parameters'
        self.assertEqual(self.compare(), [])
        self.asset['placements'][-1]['definition']['widget']['spec']['ignoredFilters'] = ['choose']
        with self.assertRaisesRegex(ValueError, 'ignored_control'):
            self.compare()

    def test_cross_filter_and_drill_preserve_unaffected_placements(self):
        for kind in ('cross_filter', 'drill'):
            self.case.update(kind=kind, control_id=self.chart)
            self.required['controls'][self.chart] = dict(affected=[self.fixed], values_sha256=digest(['A']))
            self.views()
            self.assertEqual(self.compare(), [])
            self.right['placements'][self.fixed]['applied'].clear()
            self.assertEqual(self.compare(), ['control_difference'])

    def test_only_approved_static_exclusion_can_be_absent_on_target(self):
        self.required['excluded'] = [self.note]
        self.views()
        self.assertEqual(self.compare(), [])
        self.required['excluded'] = [self.chart]
        self.views()
        with self.assertRaisesRegex(ValueError, 'invalid_visual_exclusion'):
            self.compare()

    def test_negative_subjects_cannot_receive_visuals_or_exports(self):
        for role in ('denied', 'missing_attribute'):
            self.case.update(role=role, kind='none', state='default', control_id=None)
            self.required['controls'].clear()
            for row in self.required['rows'].values():
                row.update(has_rows=False, plotted_sha256=None)
            self.views()
            self.assertEqual(self.compare(), [])
            self.right['exports'] = dict(report={})
            self.assertEqual(self.compare(), ['access_difference'])
            self.views()
            self.left['placements'] = {self.chart: {}}
            self.assertEqual(self.compare(), ['access_difference'])

    def test_delivery_must_cover_every_page_and_match_this_case(self):
        self.required.update(exports=['pdf', 'scheduled_png'], export_binding_sha256=digest('case'))
        with self.assertRaises(ValueError):
            self.compare()
        report = dict(channels=self.required['exports'], checked=4, findings=[], acceptance_authority=False)
        self.right['exports'] = dict(binding_sha256=digest('other'), report=report)
        self.assertEqual(self.compare(), ['export_scope_difference'])
        self.right['exports']['binding_sha256'] = digest('case')
        self.assertEqual(self.compare(), [])
        report['checked'] = 3
        with self.assertRaisesRegex(ValueError, 'delivery_evidence'):
            self.compare()
        report['checked'] = 4
        report['findings'].append(dict(kind='dashboard_export_held'))
        self.assertEqual(self.compare(), ['export_difference'])


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.adapter = load(SCRIPTS, 'databricks_aibi_exports')
        fixtures = load(TESTS, 'test_dashboard_exports')
        f = self.fixture = fixtures.ExportTests()
        f.root = load(TESTS, 'private_project').private_project(self) / 'delivery'
        fixtures.P.init(f.root, 'Totals', 'migration', 'dashboard', 'none',
                        migration_treatment='preserve', source_platform='databricks_aibi')
        f.frozen, f.iteration, f.reviewer = digest('candidate'), digest('iteration'), 'reviewer'
        f.save('source.txt', b'Synthetic totals')
        f.observed = {}
        f.case = dict(id='west', controls=[], action='Open', persona='reader', state={}, outputs={'total': 12},
                      context={'timezone': 'UTC', 'data_watermark': 'week-8'}, evidence=['source.txt'])
        view = dict(id='weekly', title='Total', layout='One chart', components=['total'],
                    controls=[], evidence=['source.txt'])
        plan = dict(document_id='summary', page='main', placements={'tile': 'total'}, cases=['west'])
        f.save('baseline.json', dict(schema_version=1, source_evidence=['source.txt'], views=[view], controls=[],
                                    no_controls_evidence=['source.txt'], cases=[f.case], deviations=[],
                                    dashboard_exports={'weekly': plan}))
        f.prepare('png,scheduled_pdf')
        f.supply()
        f.supply('scheduled_pdf')
        self.reviews = f.observed['dashboard_exports']
        with self.adapter.G._root_fd(f.root, fixtures.P) as (_, fd):
            pairs = [[self.adapter.G._pin(fd, row[k], fixtures.P) for k in ('receipt', 'review')]
                     for row in self.reviews]
        self.scope = dict(
            role='allowed', project_id=fixtures.P.load_project(f.root)[1]['id'], reviewer=f.reviewer,
            channels=['png', 'scheduled_pdf'], pages=['main'], case_id='west', document_id='summary',
            target_sha256=digest(f.candidate['target']), binding_sha256=digest('run-and-case'),
            baseline_path='baseline.json', baseline_sha256=fixtures.M.baseline(f.root, 'baseline.json')['baseline_sha256'],
            artifacts=f.artifacts, frozen_sha256=f.frozen, iteration_sha256=f.iteration,
            reviews_sha256=digest(pairs), references_sha256=digest(self.reviews)
        )

    def test_file_reader_matches_only_the_approved_run_and_role(self):
        run = dict(mode='rehearsal', scope_sha256=digest('scope'), run_sha256=digest('run'), read_only=True)
        case = dict(role='allowed', state='default', kind='none', control_id=None)
        binding = digest([run, case, self.scope['channels']])
        request = dict(run, case=case, channels=self.scope['channels'], side='omni', grants=[dict(operation='files')],
                       capture_sha256=digest('capture'), document_id='summary', delivery_sha256=binding)
        scope = dict(self.scope, binding_sha256=binding)
        check = self.adapter.verification_action(lambda _: (self.fixture.root, scope, self.reviews, digest(scope)))
        self.assertEqual(check(request)['delivery']['report']['checked'], 2)
        for changed in (dict(side='source'), dict(run_sha256=digest('different')), dict(document_id='other'),
                        dict(grants=[dict(operation='metadata')]), dict(case=dict(case, role='denied'))):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                check(dict(request, **changed))

    def test_verified_png_and_delivered_pdf_and_changed_attachment(self):
        root = self.fixture.root
        result = self.adapter.verify(root, self.scope, self.reviews, digest(self.scope))
        self.assertEqual(result['report']['checked'], 2)
        self.assertEqual(result['report']['findings'], [])
        self.assertFalse(result['report']['acceptance_authority'])
        with self.assertRaisesRegex(ValueError, 'approved_delivery_references'):
            self.adapter.verify(root, self.scope, self.reviews[::-1], digest(self.scope))
        for changed in (dict(role='denied'), dict(pages=['other']), dict(reviewer='other'),
                        dict(channels=['png']), dict(target_sha256=digest('other'))):
            scope = dict(self.scope, **changed)
            with self.subTest(change=changed), self.assertRaises(ValueError):
                self.adapter.verify(root, scope, self.reviews, digest(scope))
        self.fixture.save(self.fixture.receipt['artifact']['path'], b'Synthetic replacement')
        with self.assertRaises(ValueError):
            self.adapter.verify(root, self.scope, self.reviews, digest(self.scope))


if __name__ == '__main__':
    unittest.main()
