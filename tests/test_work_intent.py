"""First-run and continuation behavior at the public project entry point."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/omni-artifact-accelerator/scripts/analyst_project.py"
spec = importlib.util.spec_from_file_location("project_intake_test", SCRIPT)
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)


class WorkIntentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "engagement"

    def cli(self, *args, expect_ok=True):
        command = [sys.executable, "-I", "-S", "-B", str(SCRIPT), *map(str, args)]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if expect_ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def test_host_guidance_keeps_unanswered_choices_open(self):
        root = SCRIPT.parents[3]
        for entry in (root / "AGENTS.md", root / "CLAUDE.md",
                      root / ".cursor/rules/omni-artifact-entry.mdc", SCRIPT.parents[1] / "SKILL.md"):
            with self.subTest(entry=entry.name):
                guide = " ".join(entry.read_text(encoding="utf-8").casefold().split())
                self.assertIn("ask how people will use the result", guide)
                self.assertIn("confirm a recommendation before selecting any new destination", guide)
                self.assertNotIn("choose the surface from the user", guide)
                self.assertNotIn("preserve a named source", guide)

    def test_named_source_does_not_choose_work_treatment_or_target(self):
        args = ("init", "--output", self.root, "--name", "Friday backlog",
                "--source-platform", "tableau", "--source-kind", "dashboard")
        self.assertEqual(self.cli(*args)["status"], "choose_work_type")
        move = (*args, "--mode", "migration")
        self.assertEqual(self.cli(*move)["status"], "choose_migration_treatment")
        for treatment in ("preserve", "redesign"):
            pending = self.cli(*move, "--migration-treatment", treatment)
            self.assertIsNone(pending["recommendation"])
            self.assertFalse(pending["initialized"])
        self.assertFalse(self.root.exists())

    def test_questions_precede_initialization(self):
        fields = ("--output", self.root, "--name", "Service", "--surface", "app")
        self.assertEqual(self.cli("init", *fields)["choices"], ["migration", "enhancement", "net-new"])
        self.assertEqual(self.cli("init", *fields, "--mode", "migration")["choices"], ["preserve", "redesign"])
        self.assertFalse(self.root.exists())
        self.cli("init", *fields, "--mode", "migration", "--migration-treatment", "preserve")
        result = self.cli("plan", "--project", self.root)
        self.assertIsNone(result["intake_question"])
        self.assertEqual(set(result["joint_assessment"]["actions"]), {"dma", "oaa"})
        self.assertEqual(result["joint_assessment"]["observations"]["model_fit"], "unassessed")
        self.assertEqual(result["migration_treatment"], "preserve")

    def test_missing_destination_never_creates_an_engagement(self):
        cases = [
            ('Looker', 'Dashboard', 'preserve', ('--dashboard-fit', 'Captured date control and drill'), 'dashboard'),
            ('Looker', 'Dashboard', 'preserve', (), None),
            ('looker', 'dashboard', 'preserve', ('--requires-app',), 'app'),
            ('looker', 'dashboard', 'redesign', (), None),
            ('looker', 'look', 'preserve', (), None),
            ('Looker Studio', 'dashboard', 'preserve', (), None),
            ('domo', 'dashboard', 'preserve', (), None),
            ('domo', 'pro-code-app', 'preserve', (), None),
            ('tableau', 'workbook', 'preserve', (), None),
            ('powerbi', 'report', 'redesign', (), None),
            ('lightdash', 'dashboard', 'preserve', (), None),
            ('sigma', 'workbook', 'redesign', (), None),
            ('looker', 'dashboard', 'redesign', ('--dashboard-fit', 'Existing controls fit'), None),
            (None, None, 'preserve', (), None),
        ]
        # A source dashboard, even with dashboard-compatible interactions, cannot opt another tool into Looker routing.
        for platform in ('tableau', 'powerbi', 'domo', 'hex', 'qlik', 'thoughtspot', 'metabase',
                         'microstrategy', 'cognos', 'businessobjects', 'ssrs', 'powerbi_paginated', 'crystal',
                         'webfocus', 'periscope', 'looker_studio'):
            cases.append((platform, 'dashboard', 'preserve', ('--dashboard-fit', 'Controls fit'), None))
        for i, (vendor, kind, treatment, extra, expected) in enumerate(cases):
            with self.subTest(vendor=vendor, kind=kind, treatment=treatment, extra=extra):
                root = self.root.parent / str(i)
                args = ['--source-platform', vendor, '--source-kind', kind] if vendor else []
                result = self.cli('init', '--output', root, '--name', 'Looker dashboard in project title',
                                  '--mode', 'migration', '--migration-treatment', treatment, *args, *extra)
                self.assertEqual(result['next_action'], 'confirm_destination')
                self.assertEqual(result['recommendation'], expected)
                self.assertTrue(result['next_step'].endswith('?'))
                self.assertNotIn('workbook', result['choices'])
                self.assertFalse(result['initialized'] or result['agents_dispatched'] or result['authorizes_write'])
                self.assertNotIn('surfaces', result)
                self.assertFalse(root.exists())
        sigma = self.cli('init', '--mode', 'migration', '--migration-treatment', 'preserve',
                         '--source-platform', 'sigma', '--source-kind', 'dashboard',
                         '--dashboard-fit', 'Controls fit', '--name', 'Sigma page', '--output', self.root)
        self.assertFalse(sigma['initialized'])
        self.assertEqual(sigma['next_action'], 'resolve_evidence')
        self.assertFalse(self.root.exists())

    def test_direct_init_and_cli_can_ask_before_an_output_folder_exists(self):
        pending = P.init(self.root, 'Unknown', 'migration')
        self.assertEqual(pending['status'], 'choose_migration_treatment')
        self.assertFalse(pending['initialized'])
        for vendor in (None, 'powerbi', 'tableau', 'lightdash'):
            with self.subTest(vendor=vendor):
                direct = P.init(self.root, 'Unknown', 'migration', migration_treatment='preserve',
                                source_platform=vendor)
                args = ('--source-platform', vendor) if vendor else ()
                question = self.cli('init', '--mode', 'migration', '--migration-treatment', 'preserve', *args)
                self.assertEqual(direct, question)
                self.assertFalse(question['initialized'])
                self.assertIsNone(question['recommendation'])
                self.assertEqual(set(question['choices']), {'dashboard', 'app', 'report', 'both'})
        self.assertFalse(self.root.exists())

    def test_recommended_dashboard_needs_a_decision_and_reopens_with_the_selected_target(self):
        args = ('init', '--mode', 'migration', '--migration-treatment', 'preserve', '--source-platform', 'looker',
                '--source-kind', 'dashboard', '--dashboard-fit', 'Captured date control and drill')
        self.assertEqual(self.cli(*args)['recommendation'], 'dashboard')
        for target in ('app', 'dashboard'):
            root = self.root.parent / target
            saved = self.cli(*args, '--surface', target, '--output', root, '--name', 'Selected target')
            self.assertEqual(saved['surface_routing']['basis'], 'selected_target')
            before = (root / 'project.json').read_bytes()
            plan = self.cli('plan', '--project', root)
            self.assertEqual(plan['surfaces'], [target])
            self.assertEqual(plan['surface_routing'], saved['surface_routing'])
            self.assertIsNone(plan['intake_question'])
            self.assertEqual((root / 'project.json').read_bytes(), before)
            if target == 'dashboard':
                self.assertEqual(plan['surface_routing']['dashboard_fit'], args[-1])
            self.assertEqual('app_release_policy' in P.load_project(root)[1], target == 'app')

    def test_selected_targets_override_recommendations(self):
        for i, (vendor, target, surfaces) in enumerate([
            ('looker', 'app', ['app']), ('tableau', 'dashboard', ['dashboard']),
            ('looker', 'both', ['dashboard', 'app']), ('powerbi', 'report', ['report']),
        ]):
            with self.subTest(vendor=vendor, target=target):
                result = self.cli('init', '--mode', 'migration', '--migration-treatment', 'preserve',
                                  '--name', 'Explicit target', '--output', self.root.parent / str(i),
                                  '--source-platform', vendor, '--source-kind', 'dashboard', '--surface', target)
                self.assertEqual(result['surfaces'], surfaces)
                self.assertEqual(result['surface_routing']['basis'], 'selected_target')

    def test_missing_surface_still_blocks_creation_for_other_work(self):
        for mode in ('net-new', 'enhancement'):
            error = self.cli('init', '--output', self.root, '--name', 'Existing Topic',
                             '--mode', mode, expect_ok=False)
            self.assertIn('--surface', error)
            self.assertFalse(self.root.exists())

    def test_confirmed_dashboard_fit_and_required_app_behavior_are_consistent(self):
        args = ('init', '--mode', 'migration', '--migration-treatment', 'preserve', '--output', self.root,
                '--name', 'Existing report', '--source-platform', 'looker', '--source-kind', 'dashboard')
        for extra in (('--dashboard-fit', '  '), ('--requires-app', '--dashboard-fit', 'Controls fit')):
            self.cli(*args, *extra, expect_ok=False)
            self.assertFalse(self.root.exists())

    def test_net_new_and_enhancement_keep_selected_surfaces_and_plan(self):
        for mode in ('net-new', 'enhancement'):
            for target in ('app', 'dashboard', 'both'):
                root = self.root.parent / (mode + target)
                args = ('init', '--output', root, '--name', 'Looker dashboard KPI and bar', '--mode', mode,
                        '--surface', target)
                self.cli(*args, '--source-platform', 'looker', '--source-kind', 'dashboard',
                         '--dashboard-fit', 'Interactive dashboard', expect_ok=False)
                self.assertFalse(root.exists())
                self.cli(*args)
                saved = P.load_project(root)[1]
                self.assertEqual(saved['surfaces'], ['dashboard', 'app'] if target == 'both' else [target])
                plan = self.cli('plan', '--project', root)
                for state in (saved, plan):
                    self.assertNotIn('surface_routing', state)
                    self.assertNotIn('migration_treatment', state)

    def test_pending_handoff_and_conflicting_replies(self):
        P.init(self.root, "Handoff", "migration", "both")
        self.assertEqual(P.load_project(self.root)[1]["migration_treatment"], "pending")
        args = ("migration-select", "--project", self.root, "--migration-treatment")
        self.assertEqual(self.cli(*args, "redesign"), self.cli(*args, "redesign"))
        self.cli(*args, "preserve", expect_ok=False)
        self.assertEqual(P.load_project(self.root)[1]["migration_treatment"], "redesign")
        with self.assertRaisesRegex(ValueError, "recorded migration treatment changed"):
            project = json.loads((self.root / "project.json").read_text())
            project.pop("migration_treatment")
            P.write_json(self.root / "project.json", project, replace=True)
            P.load_project(self.root)

    def test_connected_host_can_record_a_pending_treatment_and_preflight_redesign(self):
        P.init(self.root, "Source handoff", "migration", "app")
        bridge = P.routing_helper("execution_bridge")
        contracts = P.routing_helper("execution_contracts")
        request = "requests/route.json"
        P.write_json(self.root / request, {"migration_treatment": "redesign"})
        args = {"operation": "migration_select", "request": request}
        self.assertEqual(bridge.call(self.root, "execution_lifecycle", args)["migration_treatment"], "redesign")
        self.assertEqual(bridge.call(self.root, "execution_lifecycle", args)["status"], "selected")
        contracts.validate("execution_lifecycle", "concept_preflight",
                           {"options": [], "source_baseline": "contracts/source-baseline.json"})
        self.assertIn("source_baseline", bridge.contract("execution_lifecycle", "concept_preflight")["optional_request_fields"])

    def test_net_new_and_existing_repairs_keep_their_modes(self):
        for mode in ("net-new", "enhancement"):
            root = self.root.parent / mode
            result = self.cli("init", "--output", root, "--name", "Use existing Topic", "--surface", "app", "--mode", mode)
            self.assertEqual(result["mode"], mode)
            self.assertNotIn("migration_treatment", P.load_project(root)[1])
            self.assertNotIn("joint_assessment", self.cli("plan", "--project", root))
        self.cli("init", "--mode", "net-new", "--migration-treatment", "redesign", expect_ok=False)
        self.assertFalse(self.root.exists())

    def test_older_engagement_resumes_its_saved_policy(self):
        P.init(self.root, "Historical", "migration", "dashboard")
        project = P.load_project(self.root)[1]
        project.pop("migration_treatment")
        P.write_json(self.root / "project.json", project, replace=True)
        self.assertNotIn("migration_treatment", self.cli("plan", "--project", self.root))
        self.cli("migration-select", "--project", self.root, "--migration-treatment", "preserve", expect_ok=False)
