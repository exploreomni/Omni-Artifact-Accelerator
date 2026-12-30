"""First-party synthetic hosts only. These tests never contact an Omni tenant."""
import copy
import contextlib
from dataclasses import asdict
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_looker_app as apps
import test_native_publish as publishing
import test_omni_native as dashboards

n = dashboards.native
process = n.CLI_PROCESS
gate = publishing.W


class Host:
    executable = "a" * 64

    def __init__(self, fake=None):
        self.fake = fake
        self.approvals = []
        self.calls = []
        self.allow = True
        self.updates = {}
        self.preflight = True

    def qualify_execution(self, policy):
        assert policy["protocol"] == "oaa-managed-v1" and "private_cwd" in policy["require"]
        return {"qualified": True, "binding_sha256": n.digest(policy), "executable_sha256": self.executable}

    def authorize(self, binding):
        self.approvals.append(binding)
        return {"authorized": self.allow, "binding_sha256": n.digest(binding), "reference": "fixture-approval"}

    def preflight_create(self, binding):
        return self.preflight

    def execute_bounded(self, binding, payload):
        self.calls.append(binding)
        result = {"binding_sha256": n.digest(binding), "executable_sha256": self.executable, "stderr_bytes": 0,
                  "stdout": b"ok", "cleanup_verified": True}
        if binding["transport"] == "cli":
            result["returncode"] = 0
            if self.fake:
                env = {n.TargetConfig.token_env: self.fake.credential_marker} if binding["credential"] else {}
                completed = self.fake.runner(["omni", *binding["argv"]], input=payload, shell=False, env=env)
                result.update(returncode=completed.returncode, stdout=completed.stdout)
        else:
            result.update(status=200, headers={})
            if self.fake:
                status, headers, raw = self.fake.http(binding["method"], binding["url"], self.fake.credential_marker,
                                                      json.loads(payload) if payload else None, binding["max_stdout"])
                result.update(status=status, headers=headers, stdout=raw)
        result.update(self.updates)
        return result


class Executor(unittest.TestCase):
    def test_unqualified_or_drifting_host_never_executes(self):
        scope = {"operation": "read"}
        for invalid in (None, {"qualified": True}, object()):
            with self.assertRaises(process.ProcessError):
                process.ManagedExecutor(invalid, "omni", scope)
        host = Host()
        executor = process.ManagedExecutor(host, "omni", scope)
        host.executable = "b" * 64
        with self.assertRaises(process.ProcessError):
            executor.run(["--version"])
        self.assertFalse(host.calls)

    def test_credentials_never_leak_and_bounds_cleanup_are_required(self):
        host = Host()
        executor = process.ManagedExecutor(host, "omni", {"operation": "read"})
        for command in (["documents", "v2-delete"], ["documents", "v2-patch-draft-by-identifier"],
                        ["--version"]):
            with self.assertRaises(process.ProcessError):
                executor.run(command, credential=True)
        self.assertFalse(host.calls)
        for bad in ({"cleanup_verified": False}, {"stdout": b"abcd"}, {"stderr_bytes": 65537},
                    {"binding_sha256": "a" * 64}, {"timed_out": True}, {"cancelled": True}):
            host.updates = bad
            with self.subTest(bad=bad), self.assertRaises(process.ProcessError):
                executor.run(["--version"], max_stdout=3)
        with patch.object(host, "execute_bounded", side_effect=TimeoutError("sensitive-credential")):
            with self.assertRaises(process.ProcessError) as caught:
                executor.run(["--version"])
            self.assertNotIn("sensitive-credential", str(caught.exception))

    def test_mismatched_authority_does_not_send(self):
        host = Host()
        executor = process.ManagedExecutor(host, "omni", {"operation": "draft",
                                             "target": {"base_url": "https://synthetic.invalid"}})
        approval = executor.authorize({"method": "PATCH", "path": "https://synthetic.invalid/api/draft",
                                       "input_sha256": n.digest({})})
        for data in (b"other", b"{}"):
            with self.assertRaises(process.ProcessError):
                executor.request("PATCH", "/api/draft", data, max_bytes=4096, approval=approval)
        self.assertFalse(host.calls)


class NamedDraft(unittest.TestCase):
    write = dashboards.NativeTests.write
    prepare = dashboards.NativeTests.prepare

    def setUp(self):
        # Use the existing historical Sigma fixture, replacing only its injected
        # CLI/HTTP test doubles with the actual managed adapter and a fake host.
        constructor = n.NativeAdapter

        def adapter(root, target, runner, http):
            self.host = Host(runner.__self__)
            return constructor(root, target, managed_host=self.host)

        with patch.object(n, "NativeAdapter", adapter):
            dashboards.NativeTests.setUp(self)
        os.environ.pop("OAA_TEST_TOKEN", None)

    def test_dashboard_rechecks_host_approval_live_edits_and_named_draft_readback(self):
        # A legacy managed host must never silently substitute its default token.
        scoped = Host()
        with self.assertRaisesRegex(n.NativeError, 'verify the selected'):
            n.NativeAdapter(self.root, self.target, managed_host=scoped, api_profile='retail')
        qualify = scoped.qualify_execution
        def selected(policy):
            self.assertEqual(policy['scope']['api_profile'], {
                'origin': self.target.base_url, 'profile': 'retail', 'provider': 'omni'})
            self.assertIn('bind_selected_api_profile', policy['require'])
            return dict(qualify(policy), api_profile_verified=True)
        with patch.object(scoped, 'qualify_execution', side_effect=selected):
            managed = n.NativeAdapter(self.root, self.target, managed_host=scoped, api_profile='retail')
            managed._managed.run(['--version'])
        with self.assertRaisesRegex(process.ProcessError, 'verify the selected'):
            managed._managed.run(['--version'])
        self.assertEqual(len(scoped.calls), 1)
        self.write("target.json", asdict(self.target))
        with contextlib.redirect_stdout(io.StringIO()) as capture, patch.object(process, "command",
                side_effect=AssertionError("A managed route cannot probe local credentials or tools")):
            self.assertEqual(n.main(["--workspace", str(self.root), "--target", "target.json", "inspect"],
                                    managed_host=self.host), 0)
        self.assertEqual(json.loads(capture.getvalue())["target"], asdict(self.target))
        candidate = self.prepare()
        self.host.allow = False
        with self.assertRaisesRegex(n.NativeError, "authorization"):
            self.adapter.execute(candidate, "caller-label")
        self.host.allow = True
        self.fake.state["name"] = "A concurrent edit"
        with self.assertRaisesRegex(n.NativeError, "drift"):
            self.adapter.execute(candidate, "caller-label")
        self.assertEqual(self.fake.patch_count, 0)
        self.fake.state["name"] = "Development sales"
        preserved = copy.deepcopy(self.fake.state["queryPresentations"]["data"]["1"])
        receipt = self.adapter.execute(candidate, "caller-label")
        self.assertEqual(receipt["status"], "readback_matched")
        self.assertEqual(receipt["approval"]["binding_sha256"], n.digest(self.host.approvals[-1]))
        self.assertEqual(self.fake.state["queryPresentations"]["data"]["1"], preserved)
        self.assertEqual(self.fake.patch_count, 1)
        self.assertNotIn(self.fake.credential_marker, json.dumps(self.host.calls))
        job = self.adapter.export_start(candidate, "export.json", "state.json", "export-review")
        self.assertEqual(self.host.approvals[-1]["action"], "dashboard_draft_export")
        self.assertEqual(job["status"], "submitted")
        self.adapter.export_status(job["export_id"])
        self.assertEqual(self.adapter.export_file(job["export_id"])["status"], "downloaded")

    def test_timeout_after_send_reconciles_without_replay(self):
        candidate = self.prepare()
        self.fake.mode = "timeout"
        self.assertEqual(self.adapter.execute(candidate, "review")["status"], "outcome_unknown")
        with self.assertRaisesRegex(ValueError, "never replay"):
            self.adapter.execute(candidate, "other-label")
        self.assertEqual(self.adapter.reconcile(candidate)["status"], "readback_matched")
        self.assertEqual(self.fake.patch_count, 1)

    def app_config(self, configure):
        project = apps.v.load(self.root, "project.json")
        project["surfaces"] = ["app"]
        self.write("project.json", project)
        apps.v.prepare(self.root, "source.json", "inventory.json", "app-source.json")
        requirements = apps.v.load(self.root, "app-source.json")
        requirements.update(route="reuse_existing", route_reference="synthetic-route-decision")
        self.write("requirements.json", requirements)
        constructor = apps.app.AppNativeAdapter

        def adapter(root, target, runner, http):
            self.host = Host(runner.__self__)
            return constructor(root, target, managed_host=self.host)

        with patch.object(apps.app, "AppNativeAdapter", adapter):
            return configure(self.root)

    def test_named_app_patch_and_offline_readback(self):
        config = self.app_config(apps.configure_app)
        live = config["adapter"]
        live.capture_baseline(config["baseline_spec"], config["baseline_path"])
        prepared = live.prepare(config["candidate_spec"])
        receipt = live.execute(prepared["candidate_sha256"], "app-review")
        self.assertEqual(receipt["status"], "readback_matched")
        self.assertEqual(self.host.approvals[-1]["action"], "app_draft_patch")
        apps.v.coverage(self.root, "requirements.json", prepared["path"], [], "app-coverage.json")
        calls = len(self.host.calls)
        proof = apps.app.validate_delivery(self.root, prepared["path"],
            f'.omni-app-native/executions/{prepared["candidate_sha256"]}/receipt.json', "app-coverage.json")
        self.assertFalse(proof["native_verified"])
        self.assertEqual(len(self.host.calls), calls)
        self.assertFalse(hasattr(apps.app.AppEvidence, "execute"))

    def test_initial_app_create_and_offline_readback(self):
        # Use only the synthetic workbook fixture. No Hex import, YAML parser or JS runtime.
        from test_hex_app import configure_initial_app
        initial = self.app_config(configure_initial_app)
        live = initial["adapter"]
        live.capture_initial_baseline(initial["baseline_spec"], initial["baseline_path"])
        prepared = live.prepare_initial(initial["candidate_spec"])
        receipt = live.execute_initial(prepared["candidate_sha256"], "initial-review")
        self.assertEqual(receipt["status"], "readback_matched")
        self.assertEqual(self.host.approvals[-1]["action"], "app_initial_put")
        apps.v.coverage(self.root, "requirements.json", prepared["path"], [], "initial-coverage.json")
        proof = apps.app.validate_delivery(self.root, prepared["path"],
            f'.omni-app-native/executions/{prepared["candidate_sha256"]}/receipt.json', "initial-coverage.json")
        self.assertFalse(proof["native_verified"])


class Publication(unittest.TestCase):
    def fixture(self, cls):
        fixture = cls()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.stage()
        return fixture, fixture.prepare()

    def test_create_preflight_and_conflict_never_retries(self):
        fixture, request = self.fixture(publishing.C.NativeCreate)
        host = Host()
        host.preflight = False
        with self.assertRaisesRegex(ValueError, "identity"):
            gate.execute(fixture.root, request, host=host)
        self.assertFalse(host.calls)
        host.preflight = True
        host.updates["status"] = 409
        result = gate.execute(fixture.root, request, host=host)
        self.assertEqual(result["status"], "outcome_unknown")
        self.assertEqual(host.approvals[-1]["action"], "create_publication")
        with self.assertRaisesRegex(ValueError, "Prior attempt"):
            gate.execute(fixture.root, request, host=host)
        self.assertEqual(len(host.calls), 1)

    def test_publish_approval_rechecks_snapshot_and_requires_readback(self):
        fixture, request = self.fixture(publishing.Publish)
        host = Host()
        changed = copy.deepcopy(fixture.snapshot)
        changed["app"]["html"] = "analyst edit"
        with patch.object(host, "read_draft", create=True, side_effect=[fixture.snapshot, changed]):
            with self.assertRaises(ValueError):
                gate.execute(fixture.root, request, host=host)
        self.assertFalse(host.calls)
        host.read_draft = lambda target: copy.deepcopy(fixture.snapshot)
        result = gate.execute(fixture.root, request, host=host)
        self.assertEqual(host.approvals[-1]["action"], "publish_main_draft")
        self.assertEqual(result["status"], "submitted_readback_required")
        self.assertFalse(result["readback_verified"])
        self.assertEqual(host.calls[-1]["method"], "POST")
        self.assertTrue(host.calls[-1]["url"].endswith("/api/v2/documents/operations/draft/publish"))
        checked = publishing.A.verify_publish(request, *fixture.captures(request), project=fixture.root)
        self.assertEqual(checked["status"], "exact_publication_readback")


if __name__ == "__main__":
    unittest.main()
