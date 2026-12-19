"""Offline checks of the Sigma destination question and pinned route replay."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TESTS = Path(__file__).resolve().parent
SCRIPT = TESTS.parent / 'skills/omni-artifact-accelerator/scripts/analyst_project.py'


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


P = load(SCRIPT)
R = P.routing_helper('migration_route')
F = load(TESTS / 'migration_route_fixture.py')


class SigmaDestination(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / 'project'
        _, self.source, self.target = F.capture(self.base)
        self.source.update(tabs=1)
        self.behavior = self.source['behavior']
        self.behavior.update(input_tables='none', unresolved_sql=False)

    def index(self):
        return F.save(self.base, self.source, self.target)

    def assess(self):
        return R.assess(R.read_capture(self.index()))

    def init(self, destination=None):
        return P.init(self.root, 'Orders', 'migration', destination, migration_treatment='preserve',
                      assessment=self.index())

    def test_unassessed_cli_does_not_require_a_project_or_select_an_app(self):
        for extra in ([], ['--requires-app']):
            raw = subprocess.check_output([sys.executable, '-I', '-S', '-B', str(SCRIPT), 'init',
                '--mode', 'migration', '--migration-treatment', 'preserve', '--source-platform', 'Sigma',
                '--source-kind', 'workbook', *extra], cwd=self.base)
            question = json.loads(raw)
            self.assertFalse(question['initialized'])
            self.assertIsNone(question['recommendation'])
            self.assertIn('Sigma', question['next_step'])
            self.assertFalse(question['authorizes_write'])
        self.assertFalse(self.root.exists())

    def test_explicit_manual_choices_keep_standard_review(self):
        def manual(surface, **options):
            return P.init(self.root, 'Manual', 'migration', surface, migration_treatment='preserve',
                          source_platform='sigma', **options)

        with self.assertRaisesRegex(ValueError, 'assessment_required'):
            manual('workbook')
        with self.assertRaisesRegex(ValueError, 'required_app'):
            manual('dashboard', requires_app=True)
        self.assertFalse(self.root.exists())
        self.assertEqual(manual('dashboard')['surfaces'], ['dashboard'])
        self.assertNotIn('migration_route', P.load_project(self.root)[1])

    def test_single_query_offers_workbook_and_honors_alternate_selection(self):
        result = self.init()
        self.assertFalse(result['initialized'])
        self.assertEqual(result['choices'], ['workbook', 'dashboard', 'app'])
        self.assertIn('workbook', result['summary'])
        self.assertTrue(result['express_eligible'])
        self.assertFalse(self.root.exists())
        self.init('app')
        route = P.load_project(self.root)[1]['migration_route']
        self.assertEqual(route['destination'], 'app')
        self.assertEqual(route['selection'], 'explicit')
        self.assertFalse(route['express'])

    def test_tab_controls_and_placements_use_standard_dashboard_review(self):
        self.source.update(tabs=2, queries=2, placements=3, visible_tiles=3)
        control = self.source['controls'][0]
        control['targets'] = [control.pop('target'), 'weekly-sales']
        self.behavior.update(pivots=True, hidden_dependencies=True)
        result = self.init()
        self.assertIn('tabs', result['summary'])
        self.assertEqual(result['recommendation'], 'dashboard')
        self.assertFalse(result['express_eligible'])
        self.assertFalse(self.root.exists())
        with self.assertRaisesRegex(ValueError, 'workbook_not_qualified'):
            self.init('workbook')
        self.init('dashboard')
        self.assertFalse(P.load_project(self.root)[1]['migration_route']['express'])

    def test_pivots_and_hidden_dependencies_require_full_review(self):
        for name in ('pivots', 'hidden_dependencies'):
            self.behavior[name] = True
            result = self.assess()
            self.assertEqual(result['recommendation'], 'dashboard')
            self.assertFalse(result['express_eligible'])
            self.behavior[name] = False
        # The multi-placement control form must not bypass the one-placement check.
        self.source['controls'][0]['targets'] = ['other']
        self.assertIsNone(self.assess()['recommendation'])

    def test_input_table_use_determines_if_an_app_is_needed(self):
        self.behavior.update(input_tables='read_only')
        result = self.assess()
        self.assertEqual(result['recommendation'], 'dashboard')
        self.assertFalse(result['express_eligible'])
        for changes in ({'input_tables': 'editable'}, {'input_tables': 'none', 'custom_workflow': True},
                        {'writeback': True, 'custom_workflow': False}):
            self.behavior.update(changes)
            result = self.init()
            self.assertEqual(result['recommendation'], 'app')
            self.assertEqual(result['choices'], ['app'])
            with self.assertRaisesRegex(ValueError, 'required_app'):
                self.init('dashboard')
        self.assertFalse(self.root.exists())
        self.target['capabilities']['app'] = False
        self.assertIsNone(self.assess()['recommendation'])
        with self.assertRaisesRegex(ValueError, 'app_unavailable'):
            self.init('app')
        del self.target['capabilities']['app']
        self.init('app')
        self.assertEqual(P.load_project(self.root)[1]['surfaces'], ['app'])

    def test_unknown_editing_or_missing_sql_asks_before_starting(self):
        for changes, hint, error in (({'input_tables': 'unknown'}, 'edit', 'input_table_usage'),
                                     ({'input_tables': 'read_only', 'unresolved_sql': True}, 'SQL', 'source_sql')):
            self.behavior.update(changes)
            result = self.init()
            self.assertEqual(result['next_action'], 'resolve_evidence')
            self.assertEqual(result['model_fit'], 'incomplete')
            self.assertIn(hint, result['next_step'])
            self.assertIsNone(result['recommendation'])
            self.assertFalse(result['choices'])
            with self.assertRaisesRegex(ValueError, error):
                self.init('app')
            self.assertFalse(self.root.exists())

    def test_missing_evidence_never_selects_a_fallback(self):
        for obj, key, bad in ((self.source, 'tabs', None), (self.source, 'queries', True),
                              (self.behavior, 'writeback', None), (self.behavior, 'unresolved_sql', 'false'),
                              (self.behavior, 'unresolved_calculations', True), (self.target, 'topic', '')):
            original = obj[key]
            obj[key] = bad
            result = self.assess()
            self.assertIsNone(result['recommendation'], key)
            self.assertFalse(result['express_eligible'])
            self.assertTrue(result['next_step'])
            obj[key] = original
        self.source['tabs'] = 2
        self.target['capabilities']['dashboard'] = False
        self.assertIsNone(self.assess()['recommendation'])
        with self.assertRaisesRegex(ValueError, 'dashboard_unavailable'):
            self.init('dashboard')

    def test_saved_route_is_replayed_with_its_original_decision_and_pins(self):
        # A pre-upgrade multiple-placement decision had no recommended surface.
        self.source.update(placements=2)
        records = R.read_capture(self.index())
        route = R.decision(records, 'preserve', 'accelerator', 'app', 'sigma', 'workbook', False, _legacy=True)
        self.assertNotIn('destination_policy', route)
        self.assertIsNone(route['recommendation'])
        P.init(self.root, 'Saved', 'migration', 'app', migration_treatment='preserve', prepared_route=(route, records))
        before = (self.root / 'project.json').read_bytes()
        self.assertEqual(P.load_project(self.root)[1]['migration_route'], route)
        self.assertEqual(P.plan(self.root)['surfaces'], ['app'])
        self.assertEqual((self.root / 'project.json').read_bytes(), before)
        (self.root / 'inputs/route-source.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):
            P.load_project(self.root)

    def test_other_routes_preserve_importer_and_new_builds_and_ask_about_migrations(self):
        self.behavior.update(input_tables='unknown', unresolved_sql=True)
        records = R.read_capture(self.index())
        self.assertEqual(R.assess(records, method='importer')['next_action'], 'importer_preflight')
        redesign = R.assess(records, treatment='redesign')
        self.assertEqual(redesign['next_action'], 'confirm_destination')
        self.assertIsNone(redesign['recommendation'])
        for platform, treatment in (('sigma', 'redesign'), ('tableau', 'preserve')):
            self.assertIsNone(P.migration_surface(None, treatment, platform, 'workbook', False, None)[0])
        self.assertEqual(P.init(self.root, 'New', 'net-new', 'dashboard')['mode'], 'net-new')
        self.assertNotIn('migration_route', P.load_project(self.root)[1])


if __name__ == '__main__':
    unittest.main()
