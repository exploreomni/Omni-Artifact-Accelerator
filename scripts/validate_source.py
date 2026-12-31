#!/usr/bin/env python3
"""Fixed source-only checks; no dependency discovery, installs or native calls.

Run with python3 -I -S -B. This is a cooperating developer check, not a sandbox
for arbitrary repository code or an authenticated release/approval service.
"""
import argparse
from datetime import datetime, timezone
import errno
from functools import partial
import hashlib
import importlib.util
import importlib.machinery
import json
import os
from pathlib import Path
import re
import runpy
import stat
import sys
import sysconfig
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "dependency-changes": "tests/test_dependency_changes.py",
    "dependency-review": "tests/test_dependency_review.py",
    "source-runner": "tests/test_source_runner.py",
    "windows-paths": "tests/test_windows_paths.py",
    "parity-runner": "tests/test_parity_runner.py",
    "chat-setup": "tests/test_chat_setup.py",
    "text-encoding": "tests/test_text_encoding.py",
    "text-recovery": "tests/test_text_recovery.py",
    "workspace-setup": "tests/test_workspace_setup.py",
    "accelerator-setup": "tests/test_accelerator_setup.py",
    "accelerator-start": "tests/test_accelerator_start.py",
    "accelerator-interview": "tests/test_accelerator_interview.py",
    "migration-environment": "tests/test_migration_environment.py",
    "sigma-interview": "tests/test_sigma_interview.py",
    "sigma-destination": "tests/test_sigma_destination.py",
    "sigma-pilot": "tests/test_sigma_pilot.py",
    "api-setup": "tests/test_api_setup.py",
    "looker-profile": "tests/test_looker_profile.py",
    "looker-login": "tests/test_looker_login.py",
    "interview-recovery": "tests/test_interview_recovery.py",
    "omni-cli-setup": "tests/test_omni_cli_setup.py",
    "cursor-entry": "tests/test_cursor_entry.py",
    "work-intent": "tests/test_work_intent.py",
    "migration-route": "tests/test_migration_route.py",
    "bi-import-handoff": "tests/test_bi_import_handoff.py",
    "analytical-workbook": "tests/test_analytical_workbook.py",
    "migration-workbook-entry": "tests/test_migration_workbook_entry.py",
    "migration-register": "tests/test_migration_register.py",
    "migration-workbook-excel": "tests/test_migration_workbook_excel.py",
    "migration-work-log": "tests/test_migration_work_log.py",
    "migration-stage-gates": "tests/test_migration_stage_gates.py",
    "migration-fidelity": "tests/test_migration_fidelity.py",
    "dashboard-exports": "tests/test_dashboard_exports.py",
    "dashboard-export-policy": "tests/test_dashboard_export_policy.py",
    "host-entry": "tests/test_host_entry.py",
    "app-experience-release": "tests/test_app_experience_release.py",
    "native-consumers": "tests/test_native_data_consumers.py",
    "native-input-handoff": "tests/test_native_input_handoff.py",
    "native-publish": "tests/test_native_publish.py",
    "windows-app-publish": "tests/test_windows_app_publish.py",
    "dma-topic-policy": "tests/test_dma_topic_policy.py",
    "dma-native-topics": "tests/test_dma_native_topics.py",
    "semantic-lane": "tests/test_semantic_lane.py",
    "semantic-placement-handoff": "tests/test_cowork_placement.py",
    "semantic-modeler": "tests/test_semantic_modeler.py",
    "semantic-branch": "tests/test_semantic_branch.py",
    "semantic-native": "tests/test_semantic_native.py",
    "semantic-governance": "tests/test_semantic_governance.py",
    "semantic-verification": "tests/test_semantic_verification.py",
    "semantic-continuation": "tests/test_semantic_continuation.py",
    "wave-parity-bridge": "tests/test_wave_parity_bridge.py",
    "migration-batch-intake": "tests/test_migration_batch_intake.py",
    "looker-parity": "tests/test_looker_parity.py",
    "looker-workbook-audit": "tests/test_looker_workbook_audit.py",
    "looker-row-limits": "tests/test_looker_row_limits.py",
    "looker-maps": "tests/test_looker_maps.py",
    "looker-presentation": "tests/test_looker_presentation.py",
    "dashboard-render": "tests/test_dashboard_render.py",
    "custom-chart-rules": "tests/test_custom_chart_rules.py",
    "custom-chart-render": "tests/test_dashboard_render_custom.py",
    "custom-chart-publication": "tests/test_custom_chart_publication.py",
    "custom-chart-repair": "tests/test_custom_chart_repair.py",
    "custom-chart-inventory": "tests/test_custom_chart_inventory.py",
    "dashboard-rebuild": "tests/test_dashboard_rebuild.py",
    "dashboard-visual-native": "tests/test_dashboard_visual_native.py",
    "looker-compile": "tests/test_looker_compilation.py",
    "looker-compile-plan": "tests/test_looker_compile_plan.py",
    "looker-compile-handoff": "tests/test_looker_compile_handoff.py",
    "looker-mcp": "tests/test_looker_mcp.py",
    "looker-windows-preview": "tests/test_looker_windows_preview.py",
    "semantic-release": "tests/test_semantic_release.py",
    "experience-intent": "tests/test_experience_intent.py",
    "experience-continuity": "tests/test_experience_continuity.py",
    "experience-packet-scope": "tests/test_experience_packet_scope.py",
    "engagement-bootstrap": "tests/test_engagement_bootstrap.py",
    "execution-preparation": "tests/test_execution_preparation.py",
    "validation-snapshot": "tests/test_validation_snapshot.py",
    "selective-reads": "tests/test_selective_reads.py",
    "context-layout": "tests/test_context_layout.py",
    "execution-bridge": "tests/test_execution_bridge.py",
    "net-new-build": "tests/test_net_new_build.py",
    "net-new-delivery": "tests/test_net_new_delivery.py",
    "execution-runtime": "tests/test_execution_runtime.py",
    "execution-qualification": "tests/test_execution_qualification.py",
    "assembly-provenance": "tests/test_assembly_provenance.py",
    "analytical-evidence": "tests/test_analytical_evidence.py",
    "native-demo": "tests/test_native_demo.py",
    "visual-mcp": "tests/test_visual_mcp.py",
    "visual-workflow": "tests/test_visual_workflow.py",
    "context-packets": "tests/test_context_packets.py",
    "design-intent": "tests/test_design_intent.py",
    "execution-efficiency": "tests/test_execution_efficiency.py",
    "incremental-gates": "tests/test_incremental_gates.py",
    "task-operations": "tests/test_task_operations.py",
    "domo-evidence": "tests/test_domo_evidence.py",
    "domo-connected": "tests/test_domo_connected.py",
    "domo-workflow": "tests/test_domo_visual_workflow.py",
    "sigma-evidence": "tests/test_sigma_evidence.py",
    "sigma-connected": "tests/test_sigma_connected.py",
    "report-native": "tests/test_report_native.py",
    "rdl-report": "tests/test_rdl_report.py",
    "report-source-capture": "tests/test_report_source_capture.py",
    "crystal-report": "tests/test_crystal_report.py",
    "report-source-host": "tests/test_report_source_host.py",
    "report-source-integration": "tests/test_report_source_integration.py",
    "report-contract": "tests/test_report_contract.py",
    "report-routing": "tests/test_report_routing.py",
    "metadata": "scripts/check_package.py",
    "cli": "tests/test_security_cli.py",
    "app-resources": "tests/test_security_app_resources.py",
    "intake": "tests/test_security_intake.py",
    "denial": "tests/test_security_denial.py",
    "workflow": "tests/test_delivery_workflow.py",
    "native-query": "tests/test_native_query_probe.py",
    "native-authoring": "tests/test_native_authoring.py",
    "native-create": "tests/test_native_create.py",
    "native-readback": "tests/test_native_readback.py",
    "assembly": "tests/test_experience_assembly.py",
    "product-intent": "tests/test_product_intent.py",
    "data-refresh": "tests/test_data_refresh_gates.py",
    "periscope-bridge": "tests/test_periscope_visual_bridge.py",
    "periscope-capture": "tests/test_periscope_capture.py",
    "periscope-projection": "tests/test_periscope_capture_projection.py",
    "periscope-integration": "tests/test_periscope_integration.py",
    "periscope-host": "tests/test_periscope_host.py",
    "metabase-capture": "tests/test_metabase_capture.py",
    "metabase-projection": "tests/test_metabase_visual.py",
    "metabase-integration": "tests/test_metabase_integration.py",
    "metabase-host": "tests/test_metabase_host.py",
    "businessobjects-projection": "tests/test_businessobjects_visual.py",
    "businessobjects-capture": "tests/test_businessobjects_capture.py",
    "businessobjects-host": "tests/test_businessobjects_host.py",
    "businessobjects-integration": "tests/test_businessobjects_integration.py",
    "cognos-projection": "tests/test_cognos_visual.py",
    "cognos-host": "tests/test_cognos_host.py",
    "cognos-integration": "tests/test_cognos_integration.py",
    "microstrategy-capture": "tests/test_microstrategy_capture.py",
    "microstrategy-projection": "tests/test_microstrategy_visual.py",
    "microstrategy-host": "tests/test_microstrategy_host.py",
    "microstrategy-integration": "tests/test_microstrategy_integration.py",
    "microstrategy-mcp": "tests/test_microstrategy_mcp.py",
    "qlik-capture": "tests/test_qlik_capture.py",
    "qlik-projection": "tests/test_qlik_visual.py",
    "qlik-host": "tests/test_qlik_host.py",
    "qlik-integration": "tests/test_qlik_integration.py",
    "qlik-mcp": "tests/test_qlik_mcp.py",
    "thoughtspot-capture": "tests/test_thoughtspot_capture.py",
    "thoughtspot-projection": "tests/test_thoughtspot_visual.py",
    "thoughtspot-host": "tests/test_thoughtspot_host.py",
    "thoughtspot-integration": "tests/test_thoughtspot_integration.py",
    "thoughtspot-mcp": "tests/test_thoughtspot_mcp.py",
    "webfocus-bridge": "tests/test_webfocus_visual.py",
    "webfocus-capture": "tests/test_webfocus_capture.py",
    "webfocus-integration": "tests/test_webfocus_integration.py",
    "webfocus-host": "tests/test_webfocus_host.py",
    "stage-gates": "tests/test_stage_gates.py",
    "stage-gate-integration": "tests/test_stage_gate_integration.py",
    "conversation-choice": "tests/test_conversation_choice.py",
    "native-stage-gates": "tests/test_native_stage_gate.py",
    "execution-readiness": "tests/test_execution_readiness.py",
    "experience-contract": "tests/test_experience_contract.py",
    "experience-enforcement": "tests/test_experience_enforcement.py",
}
# Journal integration cases revalidate retained source and candidate evidence.
# Keep them bounded without turning a larger valid fixture into a false failure.
CASE_TIMEOUTS = {name: 120 for name in ('workflow', 'product-intent', 'stage-gates', 'dashboard-visual-native', 'custom-chart-render',
    'stage-gate-integration', 'conversation-choice', 'native-stage-gates', 'native-create', 'native-readback',
    'experience-enforcement', 'data-refresh', 'periscope-integration', 'metabase-integration', 'webfocus-integration', 'thoughtspot-integration', 'qlik-integration', 'microstrategy-integration', 'cognos-integration', 'businessobjects-integration', 'report-native', 'report-source-integration')}
# The three-route native authorization suite repeats complete source-bound
# lifecycles. Keep a bounded allowance separate from runtime transport deadlines.
CASE_TIMEOUTS.update({'dma-native-topics':180,'dma-topic-policy':120})
CASE_TIMEOUTS.update({'semantic-release':180, 'semantic-lane':120, 'semantic-native':120})
CASE_TIMEOUTS.update({'app-experience-release':240, 'native-publish':360, 'host-entry':120})
CASE_TIMEOUTS['native-stage-gates'] = 600
CASE_TIMEOUTS['windows-app-publish'] = 600
CASE_TIMEOUTS['migration-stage-gates'] = 240
CASE_TIMEOUTS.update({'execution-runtime': 120, 'execution-bridge': 120, 'native-demo': 480})
CASE_TIMEOUTS.update({'execution-preparation': 120, 'validation-snapshot': 120, 'selective-reads': 120, 'context-layout': 120})
CASE_TIMEOUTS.update({'experience-continuity': 180, 'engagement-bootstrap': 120})
# Each synthetic build exercises repeated source, review and freeze checks.
CASE_TIMEOUTS.update({'net-new-build': 240, 'net-new-delivery': 120})
CASE_TIMEOUTS['experience-enforcement'] = 240
# Complete source-bound lifecycle suites outgrew the original whole-suite budgets.
# These finite test allowances do not change production transport deadlines,
# output limits, assertions, required coverage or activation/authorization gates.
CASE_TIMEOUTS.update({'incremental-gates': 360, 'report-routing': 60,
                      'native-create': 360, 'stage-gates': 360})
# These suites also exceeded their older bounds in a complete serial run.
# Focused runs pass; keep headroom for repeated source/evidence revalidation.
CASE_TIMEOUTS.update({'context-packets': 90, 'design-intent': 90,
                      'execution-efficiency': 90, 'conversation-choice': 240,
                      'experience-enforcement': 480})
# The explicit existing-Node lane verifies its large native binary before use.
CASE_TIMEOUTS['native-input-handoff'] = 60
# Native managed previews took 620s and 346s alongside the model smoke suite.
# Round up a 25% allowance for these two offline checks only. Even at 4x,
# both fit the bounded worker and any earlier package deadline still wins.
WINDOWS_PREVIEW_TIMEOUTS = {'dashboard-visual-native': 780, 'custom-chart-render': 450}
NODE_CASE = 'native-input-handoff'
WINDOWS = os.name == 'nt' and sys.platform == 'win32'
PATH_DIAGNOSTIC = dict(
    diagnostic='windows_path_too_long',
    recovery='Windows rejected a long path. Retry with the reviewed test copy and temporary files '
             'in shorter, private local folders. Leave saved work and system settings unchanged.')
NO_NODE = 'Node runtime not selected'
NO_PACKAGED_CLI = 'Packaged Omni CLI adapter unavailable on native Windows; use the host version preview'
CHART_METHODS = {
    'custom-chart-rules': {'RulesTest.test_dates_and_instants_in_native_js_runtime'},
    'custom-chart-render': {
        'CustomReview.test_offline_renderer_port_contracts',
        'CustomReview.test_real_utc_midnight_objects_place_svg_marks_and_titles_on_the_query_day'},
}
# A platform omission is allowed only alongside its passing managed-host counterpart.
WINDOWS_EQUIVALENTS = {
    'custom-chart-render': ('CustomReview.test_frozen_preserved_tile_is_distinguished_from_a_generated_replica',
                            'CustomReview.test_managed_frozen_preservation'),
    'dashboard-visual-native': ('VisualTest.test_frozen_unreviewed_draft_requires_real_preview_authorization',
                                'VisualTest.test_managed_frozen_preview'),
}
NODE_PATH_ENV = 'OAA_SOURCE_NODE_PATH'
NODE_SHA_ENV = 'OAA_SOURCE_NODE_SHA256'
MAX_SOURCE_RUNTIME = 256 * 1024 * 1024
IGNORED = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}
STDLIB_ROOTS = {Path(sysconfig.get_path(name)).resolve() for name in ("stdlib", "platstdlib")}
if os.name == "nt":
    STDLIB_ROOTS.add((Path(sys.base_prefix) / "DLLs").resolve())
FIRST_PARTY_IMPORTS = {
    "visual_mcp": ROOT / "skills/omni-artifact-accelerator/scripts/visual_mcp.py",
    "visual_workflow": ROOT / "skills/omni-artifact-accelerator/scripts/visual_workflow.py",
    "cowork": ROOT / "skills/omni-backend-handoff/scripts/cowork.py",
    "analyst_project": ROOT / "skills/omni-artifact-accelerator/scripts/analyst_project.py",
    "test_experience_quality": ROOT / "tests/test_experience_quality.py",
    "test_design_intent": ROOT / "tests/test_design_intent.py",
    "test_design_review": ROOT / "tests/test_design_review.py",
    "test_looker_capture": ROOT / "tests/test_looker_capture.py",
    "test_looker_mcp": ROOT / "tests/test_looker_mcp.py",
    "test_windows_connected_sources": ROOT / "tests/test_windows_connected_sources.py",
    "test_looker_compilation": ROOT / "tests/test_looker_compilation.py",
    "test_looker_compile_plan": ROOT / "tests/test_looker_compile_plan.py",
    "test_looker_visual_bridge": ROOT / "tests/test_looker_visual_bridge.py",
    "test_tableau_mcp": ROOT / "tests/test_tableau_mcp.py",
}


class StandardLibraryOnly:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in sys.builtin_module_names or importlib.machinery.FrozenImporter.find_spec(fullname):
            return None
        if fullname in FIRST_PARTY_IMPORTS:
            return importlib.util.spec_from_file_location(fullname, FIRST_PARTY_IMPORTS[fullname])
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec is not None and spec.origin:
            origin = Path(spec.origin).resolve()
            if origin == FIRST_PARTY_IMPORTS.get(fullname):
                return None
            if (not {"site-packages", "dist-packages"}.intersection(origin.parts)
                    and any(origin.is_relative_to(root) for root in STDLIB_ROOTS)):
                return None
        if (fullname == "harness" or fullname.startswith("harness.")) and spec is not None:
            locations = ([spec.origin] if spec.origin else list(spec.submodule_search_locations or []))
            if locations and all(Path(p).resolve().is_relative_to(ROOT / "harness") for p in locations):
                return None
        raise ModuleNotFoundError("Dependency import outside source-only check scope")


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def source_pins():
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(ROOT.rglob("*")) if not any(part in IGNORED for part in p.relative_to(ROOT).parts)
            and p.is_file() and not p.is_symlink()}


class SourceRuntimeError(ValueError):
    """An invalid existing-runtime selection; never an acquisition request."""


def verify_node_runtime(selection):
    """Check selected existing native bytes; not approval or hostile-host isolation."""
    path, expected = selection.get('path'), selection.get('sha256')
    if not isinstance(path, str) or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected):
        raise SourceRuntimeError('source_runtime_path_and_sha256_required')
    p = Path(path)
    if (not p.is_absolute() or str(p) != path or '..' in p.parts
            or any(part.is_symlink() for part in (p, *p.parents))):
        raise SourceRuntimeError('source_runtime_requires_canonical_path_without_links')
    if WINDOWS:
        from contextlib import ExitStack
        proc = load('_source_windows', 'skills/omni-artifact-accelerator/scripts/windows_process.py')
        try:
            with ExitStack() as stack:
                proc._image(proc._files(), stack, p, expected)
        except (ValueError, OSError):
            raise SourceRuntimeError('source_runtime_pin_mismatch_or_changed') from None
        return {'path': path, 'sha256': expected}
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise SourceRuntimeError('source_runtime_file_unavailable') from None
    try:
        before = os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_SOURCE_RUNTIME
                or before.st_mode & 0o022 or not os.access(p, os.X_OK)):
            raise SourceRuntimeError('source_runtime_requires_bounded_regular_protected_executable')
        digest, size, prefix = hashlib.sha256(), 0, b''
        while True:
            block = os.read(fd, min(1024 * 1024, MAX_SOURCE_RUNTIME + 1 - size))
            if not block:
                break
            if not prefix:
                prefix = block[:4]
            size += len(block)
            if size > MAX_SOURCE_RUNTIME:
                raise SourceRuntimeError('source_runtime_byte_limit')
            digest.update(block)
        after, current = os.fstat(fd), os.stat(p, follow_symlinks=False)
        identity = lambda value: (value.st_dev, value.st_ino, value.st_mode, value.st_size,
                                  value.st_mtime_ns, value.st_ctime_ns)
        if (identity(before) != identity(after) or identity(after) != identity(current)
                or size != before.st_size or digest.hexdigest() != expected):
            raise SourceRuntimeError('source_runtime_pin_mismatch_or_changed')
        # ELF and Mach-O native executables, including universal Mach-O. No shebang.
        if prefix not in (b'\x7fELF', b'\xfe\xed\xfa\xce', b'\xce\xfa\xed\xfe',
                          b'\xfe\xed\xfa\xcf', b'\xcf\xfa\xed\xfe',
                          b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca',
                          b'\xca\xfe\xba\xbf', b'\xbf\xba\xfe\xca'):
            raise SourceRuntimeError('source_runtime_native_executable_required')
        return {'path': path, 'sha256': expected}
    except OSError:
        raise SourceRuntimeError('source_runtime_file_unavailable_or_changed') from None
    finally:
        os.close(fd)


def _transport():
    if WINDOWS:
        return load('source_process', 'skills/omni-artifact-accelerator/scripts/windows_process.py')
    return load('source_process', 'skills/omni-bi-engineer/scripts/cli_process.py')


def _case_transport():
    transport = _transport()
    if WINDOWS:
        transport.python_digest = hashlib.sha256(transport._files().read_path(
            Path(sys.executable), MAX_SOURCE_RUNTIME)).hexdigest()
    return transport


def _bounded(transport, folder, argv, timeout, *, digest=None, zone=None, data=None):
    options = dict(timeout=timeout, max_stdout=128 * 1024, max_stderr=128 * 1024)
    if WINDOWS:
        work = Path(folder) / 'p'
        transport._files().mkdir_private(work)
        env = {k: str(work) for k in ('TEMP','TMP','HOME','USERPROFILE','APPDATA','LOCALAPPDATA')}
        options.update(expected_sha256=digest or transport.python_digest, input_bytes=data)
    else:
        work = folder
        env = transport.environment(folder)
        options.update(input=data)
    if zone is not None:
        env['TZ'] = zone
    return transport.run(argv, cwd=work, env=env, **options)


def run_chart_node(selection, args, zone, data=None):
    """Run only the explicitly selected binary in a bounded, empty test workspace."""
    node = verify_node_runtime(selection)
    with tempfile.TemporaryDirectory(prefix='c-' if WINDOWS else 'oaa-chart-check-') as folder:
        result = _bounded(_transport(), folder, [node['path'], *args], 10,
                          digest=node['sha256'], zone=zone, data=data)
    verify_node_runtime(selection)
    if result.returncode:
        raise SourceRuntimeError('chart_runtime_nonzero_exit')
    return result.stdout


def _long_path(error):
    # A launcher can wrap the OS error. Never infer a cause from exception text.
    if not WINDOWS:
        return False
    for _ in range(8):
        if isinstance(error, OSError):
            code = getattr(error, 'winerror', None)
            return code == 206 or (code is None and error.errno == errno.ENAMETOOLONG)
        if error is None:
            break
        error = error.__cause__ or error.__context__
    return False


class SourceResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.completed = set()
        self.path_error = False

    def _exc_info_to_string(self, err, test):
        # Includes setup, teardown and subtest errors before unittest flattens them.
        if _long_path(err[1]):
            self.path_error = True
            return PATH_DIAGNOSTIC['recovery']
        return super()._exc_info_to_string(err, test)

    def addSuccess(self, test):
        self.completed.add(test.id().removeprefix('source_case.'))
        super().addSuccess(test)


class DashboardResult(SourceResult):
    """Measure reviewed dashboard methods without collecting arbitrary test labels."""
    def __init__(self, *args, case, **kwargs):
        super().__init__(*args, **kwargs)
        self.tracked = set(WINDOWS_EQUIVALENTS[case]).union(CHART_METHODS.get(case, ()))
        self.method_seconds = {}

    def startTest(self, test):
        super().startTest(test)
        self.method_start = time.monotonic()

    def stopTest(self, test):
        method = test.id().removeprefix('source_case.')
        if method in self.tracked and not any(item is test for item, _ in self.skipped):
            self.method_seconds[method] = round(time.monotonic() - self.method_start, 3)
        super().stopTest(test)


def _run_suite(name, module, node):
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    timed = name in WINDOWS_EQUIVALENTS
    resultclass = partial(DashboardResult, case=name) if timed else SourceResult
    if timed:
        started, cpu = time.monotonic(), time.process_time()
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2, resultclass=resultclass).run(suite)
    summary = summarize(name, result, node)
    if timed:
        # CPU is for this Python process only. Neither clock controls pass/fail.
        summary.update(run_mode='in_process', timeout_seconds=None, timing=dict(
            suite_seconds=round(time.monotonic() - started, 3),
            process_cpu_seconds=round(time.process_time() - cpu, 3),
            method_seconds=result.method_seconds))
    return summary


def summarize(name, result, node):
    """Only the exact unavailable methods count as a documented exception."""
    runtime = CHART_METHODS.get(name, set())
    packaged, managed = WINDOWS_EQUIVALENTS.get(name, (None, None))
    completed = result.completed
    pending, platform, unexpected = [], [], []
    seen = set(completed)
    for test, reason in result.skipped:
        method = test.id().removeprefix('source_case.')
        row = {'method': method, 'reason': reason}
        if method in seen:
            unexpected.append(row)
        elif not node and method in runtime and reason == NO_NODE:
            pending.append(row)
        elif WINDOWS and method == packaged and reason == NO_PACKAGED_CLI:
            # Record the exclusion independently from the managed test's result.
            row.update(managed_method=managed, managed_passed=managed in completed)
            platform.append(row)
        else:
            unexpected.append(row)
        seen.add(method)
    missing = runtime - (completed if node else {r['method'] for r in pending})
    if packaged:
        if WINDOWS:
            if managed not in completed:
                missing.add(managed)
            if len(platform) != 1:
                missing.add(packaged)
        elif packaged not in completed:
            missing.add(packaged)
    passed = bool(completed and result.wasSuccessful() and not result.expectedFailures
                  and not unexpected and not missing and len(completed) + len(result.skipped) == result.testsRun)
    incomplete = bool(pending or platform)
    return dict(case=name, tests_run=result.testsRun, tests_passed=len(completed), utf8_mode=sys.flags.utf8_mode,
                failures=len(result.failures), errors=len(result.errors), skipped=len(result.skipped),
                expected_failures=len(result.expectedFailures), unexpected_successes=len(result.unexpectedSuccesses),
                pending_runtime=pending, platform_skips=platform, unexpected_skips=unexpected,
                missing_methods=sorted(missing), required_coverage=passed and not incomplete,
                status='FAILED' if not passed else 'PENDING' if incomplete else 'PASSED',
                passed=passed, **(PATH_DIAGNOSTIC if result.path_error else {}))


def _managed_coverage(name, summary):
    """Recheck the managed counterpart before accepting a Windows child result."""
    if not WINDOWS or name not in WINDOWS_EQUIVALENTS:
        return True
    packaged, managed = WINDOWS_EQUIVALENTS[name]
    expected = dict(method=packaged, reason=NO_PACKAGED_CLI, managed_method=managed, managed_passed=True)
    return (summary.get('status') == 'PENDING' and summary.get('platform_skips') == [expected]
            and summary['platform_skips'][0]['managed_passed'] is True
            and summary.get('missing_methods') == [] and summary.get('unexpected_skips') == []
            and summary.get('errors') == summary.get('failures') == 0
            and summary.get('unexpected_successes') == summary.get('expected_failures') == 0
            and type(summary.get('pending_runtime')) is list
            and summary.get('skipped') == 1 + len(summary['pending_runtime'])
            and type(summary.get('tests_passed')) is int
            and summary.get('tests_run') == summary['tests_passed'] + summary['skipped'])


def _print_summary(summary):
    if summary['status'] == 'PENDING':
        items = summary['pending_runtime'] + summary['platform_skips']
        kind = 'platform' if summary['platform_skips'] else 'runtime'
        if summary['platform_skips'] and summary['pending_runtime']:
            kind = 'platform and runtime'
        print(f"Passed, {kind} coverage pending. {summary['tests_passed']} passed, {len(items)} pending.")
        for item in items:
            print(f"  {item['method']}: {item['reason']}")
    print(json.dumps(summary))


def _utc():
    return datetime.now(timezone.utc).isoformat()


def run_case(name, transport, node=None, multiplier=1, deadline=None, queued_at=None):
    timeout = CASE_TIMEOUTS.get(name, 30)
    if WINDOWS:
        timeout = WINDOWS_PREVIEW_TIMEOUTS.get(name, timeout) * multiplier
    started = time.monotonic()
    check = dict(case=name, passed=False, status='FAILED', required_coverage=False, exit_code=None,
                 queued_at=queued_at or _utc(), started_at=None, timeout_seconds=timeout, cleanup='not_started')
    if name in WINDOWS_EQUIVALENTS:
        check['run_mode'] = 'bounded_child'
    selected = name == NODE_CASE or (name in CHART_METHODS and node is not None)
    try:
        if deadline is not None and started >= deadline:
            check.update(status='UNRUN', reason='package_deadline')
            return check
        print(f"source check: {name} (limit {timeout}s)", file=sys.stderr, flush=True)
        argv = [sys.executable, '-I', '-S', '-B']
        if WINDOWS:
            argv.extend(['-X', 'utf8'])
        argv.extend([str(Path(__file__).resolve()), '--case', name])
        if selected:
            if node is None:
                raise SourceRuntimeError('existing_node_runtime_not_selected')
            check['runtime'] = verify_node_runtime(node)
            argv.extend(['--node-runtime', node['path'], '--node-sha256', node['sha256']])
        with tempfile.TemporaryDirectory(prefix='o-' if WINDOWS else 'oaa-source-check-') as folder:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    check.update(status='UNRUN', reason='package_deadline')
                    return check
                if remaining < timeout:
                    timeout = remaining
                    check.update(timeout_seconds=timeout, limited_by_package_deadline=True)
            check.update(started_at=_utc(), cleanup='unconfirmed')
            result = _bounded(transport, folder, argv, timeout)
            check.update(exit_code=result.returncode, output=result.stdout.decode('utf-8', 'replace'),
                         cleanup='process_finished')
        check['cleanup'] = 'complete'
        if selected:
            verify_node_runtime(node)
            check['runtime']['bytes_verified_before_and_after'] = True
        if name == 'metadata' and result.returncode == 0:
            check.update(passed=True, required_coverage=True, status='PASSED')
        else:
            try:
                summary = json.loads(check['output'].strip().splitlines()[-1])
                if summary['case'] != name or summary['status'] not in ('PASSED', 'PENDING', 'FAILED'):
                    raise ValueError()
                if summary['status'] != 'FAILED' and not _managed_coverage(name, summary):
                    raise ValueError()
                if name in WINDOWS_EQUIVALENTS:
                    # The parent owns the actual deadline, including any package cap.
                    summary.update(run_mode='bounded_child', timeout_seconds=timeout)
                if WINDOWS and summary.get('diagnostic') == PATH_DIAGNOSTIC['diagnostic']:
                    if result.returncode == 0 or summary['status'] != 'FAILED':
                        raise ValueError()
                    check.update(PATH_DIAGNOSTIC)
                    summary.update(PATH_DIAGNOSTIC)
                    check['output'] = json.dumps(summary)
                check['coverage'] = summary
                if (result.returncode == 0 and summary['passed'] is True and summary['tests_passed'] > 0
                        and summary['status'] in ('PASSED','PENDING')
                        and summary['required_coverage'] is (summary['status'] == 'PASSED')):
                    check.update(passed=True, status=summary['status'],
                                 required_coverage=summary['required_coverage'] is True)
            except (ValueError, KeyError, IndexError, TypeError):
                if name != 'metadata':
                    check['reason'] = 'missing_or_invalid_test_summary'
    except SourceRuntimeError as error:
        check.update(reason='source_runtime_unavailable')
        if _long_path(error):
            check.update(PATH_DIAGNOSTIC)
        else:
            check.update(detail=str(error))
    except transport.ProcessError as error:
        if str(error) in ('windows_process.timeout', 'CLI deadline exceeded; reconcile any write intent'):
            check.update(status='TIMEOUT', reason='package_deadline' if check.get('limited_by_package_deadline')
                         else 'case_timeout', cleanup='transport_returned')
        elif str(error) in ('windows_process.cleanup_failed', 'windows_process.cleanup_timeout'):
            check.update(reason='process_cleanup_failed', cleanup='failed')
        else:
            check.update(reason='bounded_check_failed')
            if _long_path(error):
                check.update(PATH_DIAGNOSTIC)
    except OSError as error:
        if check['cleanup'] == 'process_finished':
            check.update(reason='workspace_cleanup_failed', cleanup='failed')
        else:
            check.update(reason='bounded_check_failed')
        if _long_path(error):
            check.update(PATH_DIAGNOSTIC)
    finally:
        check.update(elapsed_seconds=round(time.monotonic() - started, 3), finished_at=_utc())
        if check['status'] != 'UNRUN':
            print(f"source check: {name} {check['status']} in {check['elapsed_seconds']}s", file=sys.stderr, flush=True)
    return check


def parallel_engagement(engagement, output):
    """Identify the other job from its pinned startup; refuse overlapping checkouts or output."""
    P = load('validation_project', 'skills/omni-artifact-accelerator/scripts/analyst_project.py')
    root, project = P.load_project(engagement)
    pointer = project.get('execution_start', {})
    P.need(isinstance(pointer, dict) and set(pointer) == {'path', 'sha256'}, 'artifact startup required')
    run, raw = P.read_json(P.relative_file(root, pointer['path']))
    P.need(P.digest(raw) == pointer['sha256'] and run.get('kind') == 'analyst_execution_start'
           and run.get('project_id') == project['id'], 'artifact startup changed')
    other = P.no_links(Path(run['package_root']))
    P.need(other.is_absolute() and other.is_dir(), 'artifact source unavailable')
    suite = ROOT.resolve()
    for protected in (root, other):
        P.need(not suite.is_relative_to(protected) and not protected.is_relative_to(suite),
               'run package validation from a separate checkout')
        P.need(output is None or not Path(output).resolve().is_relative_to(protected),
               'keep the validation report outside the artifact engagement and its checkout')
    return {'job': 'package_validation', 'artifact_start_sha256': pointer['sha256']}


def _write_new(path, value, transport):
    raw = (json.dumps(value, indent=2) + '\n').encode()
    if WINDOWS:
        transport._files().private_write(path, raw)
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())


def package_checks(transport, node, output, multiplier, deadline):
    queued_at = _utc()
    if output:
        progress = output.with_name(output.name + '.progress')
        if WINDOWS:
            transport._files().mkdir_private(progress)
        else:
            progress.mkdir(mode=0o700)
        _write_new(progress / 'queue.json', {'cases': list(CASES), 'queued_at': queued_at}, transport)
    checks = []
    for name in CASES:
        check = run_case(name, transport, node, multiplier, deadline, queued_at)
        checks.append(check)
        if output:
            _write_new(progress / (name + '.json'), check, transport)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--case", choices=CASES, metavar="NAME", help="Run one package regression case.")
    mode.add_argument("--full-package", action="store_true", help="Run all accelerator package regression cases for maintenance or release.")
    parser.add_argument("--report", help="New output JSON outside repository; never overwrites")
    parser.add_argument('--node-runtime', help='Explicit existing native Node path for handoff and chart checks only')
    parser.add_argument('--node-sha256', help='SHA-256 of that existing runtime; integrity is not approval')
    parser.add_argument('--windows-timeout-multiplier', type=int, choices=range(1,5),
                        help='Bound a focused case or scale package case deadlines on native Windows (1 to 4).')
    parser.add_argument('--package-timeout-seconds', type=int,
                        help='Optional outer time budget for the package suite, 1 to 86400 seconds')
    parser.add_argument('--alongside-engagement', help='For concurrent maintenance, check the separate artifact engagement and checkout before starting')
    args = parser.parse_args()
    try:
        return _main(parser, args)
    except OSError as error:
        if not _long_path(error):
            raise
        print(json.dumps(dict(case=args.case, status='FAILED', passed=False, required_coverage=False,
                              **PATH_DIAGNOSTIC)))
        return 1


def _main(parser, args):
    if not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode:
        parser.error("use the existing interpreter with -I -S -B")
    if bool(args.node_runtime) != bool(args.node_sha256):
        parser.error('provide both --node-runtime and --node-sha256')
    if args.package_timeout_seconds is not None and not 1 <= args.package_timeout_seconds <= 86400:
        parser.error('package budget must be between 1 and 86400 seconds')
    if args.case and args.package_timeout_seconds is not None:
        parser.error('package budget applies to package checks only')
    multiplier = args.windows_timeout_multiplier or 1
    if multiplier != 1 and not WINDOWS:
        parser.error('timeout multiplier applies to native Windows only')
    # Preserve the documented full release command with its explicit runtime pin.
    # An unscoped invocation during artifact authoring should finish immediately.
    if not (args.case or args.full_package or args.node_runtime):
        parser.error('For an App or dashboard, use analyst_project.py stage-status --project PROJECT '
                     'and verify the current artifact. For package maintenance select --case NAME or --full-package.')
    node = {'path': args.node_runtime, 'sha256': args.node_sha256} if args.node_runtime else None
    # Ambient variables never select a runtime for this maintained runner.
    os.environ.pop(NODE_PATH_ENV, None)
    os.environ.pop(NODE_SHA_ENV, None)
    # Normal imports are restricted as defense against accidental optional use.
    # Explicit first-party file loading still trusts reviewed repository source.
    sys.meta_path.insert(0, StandardLibraryOnly())
    parallel = None
    if args.alongside_engagement:
        try:
            parallel = parallel_engagement(args.alongside_engagement, args.report)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            if _long_path(exc):
                parser.error(PATH_DIAGNOSTIC['recovery'])
            parser.error(str(exc))
    if args.case:
        if WINDOWS and args.windows_timeout_multiplier is not None:
            # run_case passes only --case and any selected runtime pins to the child.
            # Keep the final line in the same flat format as an in-process result.
            check = run_case(args.case, _case_transport(), node, multiplier)
            output = check.pop('output', '').rstrip()
            if 'coverage' in check:
                output = output.rpartition('\n')[0]
                check = {**check.pop('coverage'), **check}
            if output:
                print(output)
            print(json.dumps(check))
            return int(not check['passed'])
        if args.case == NODE_CASE or (args.case in CHART_METHODS and node is not None):
            if node is None:
                parser.error('this required case needs explicit --node-runtime and --node-sha256')
            try:
                verify_node_runtime(node)
            except (OSError, SourceRuntimeError) as error:
                if _long_path(error):
                    parser.error(PATH_DIAGNOSTIC['recovery'])
                parser.error('selected existing Node runtime did not pass byte/path checks')
            if args.case == NODE_CASE:
                os.environ[NODE_PATH_ENV], os.environ[NODE_SHA_ENV] = node['path'], node['sha256']
        if args.case == "metadata":
            sys.argv = [str(ROOT / CASES[args.case])]
            runpy.run_path(sys.argv[0], run_name="__main__")
        else:
            module = load("source_case", CASES[args.case])
            if args.case in CHART_METHODS and node is not None:
                module.RUN_NODE = partial(run_chart_node, node)
            summary = _run_suite(args.case, module, node)
            _print_summary(summary)
            return int(not summary['passed'])
        return 0
    output = None
    if args.report:
        output = Path(args.report).absolute()
        if (output.resolve().is_relative_to(ROOT) or output.exists() or output.is_symlink()
                or output.with_name(output.name + '.progress').exists() or not output.parent.is_dir()
                or any(p.is_symlink() for p in (output, *output.parents))):
            parser.error("report must be a new file in an existing canonical directory outside repository")
    start = time.monotonic()
    deadline = start + args.package_timeout_seconds if args.package_timeout_seconds else None
    before = source_pins()
    transport = _case_transport()
    checks = package_checks(transport, node, output, multiplier, deadline)
    after = source_pins()
    counts = {status:sum(c['status'] == status for c in checks)
              for status in ('PASSED','PENDING','FAILED','TIMEOUT','UNRUN')}
    complete = bool(checks) and all(c['passed'] and c['required_coverage'] and c['status'] == 'PASSED' for c in checks)
    report = {"kind": "oaa_source_security_validation", "passed": complete and before == after,
              "counts": counts, "windows_timeout_multiplier": multiplier,
              "package_timeout_seconds": args.package_timeout_seconds, "elapsed_seconds": round(time.monotonic()-start,3),
              "required_coverage": complete,
              "checks": checks, "source_unchanged_during_checks": before == after,
              "source_sha256": before, "interpreter": {"path": sys.executable, "version": sys.version.split()[0]},
              "qualification": {"source_local": True, "dependency_approval": False, "host_isolation": False,
                                "native_tenant": False, "rendered": False, "release_authorized": False}}
    if parallel:
        report['concurrent_work'] = parallel
    if output:
        _write_new(output, report, transport)
    print(json.dumps({"passed": report["passed"], "counts": counts, "required_coverage": complete,
                      "checks": [{"case": c["case"], "passed": c["passed"], "status": c["status"],
                                  "required_coverage": c["required_coverage"],
                                  **(PATH_DIAGNOSTIC if c.get('diagnostic') == PATH_DIAGNOSTIC['diagnostic'] else {}),
                                  **{key: c['coverage'][key] for key in ('platform_skips', 'pending_runtime')
                                     if c.get('coverage', {}).get(key)}} for c in checks],
                      "source_unchanged": before == after, "report": str(output) if output else None}, indent=2))
    if not report["passed"]:
        for check in checks:
            if not check["passed"]:
                print(check.get("output", check.get("reason")), file=sys.stderr)
    return int(not report["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
