"""Optional paired-checkout qualification using synthetic captures and isolated Python."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

import test_looker_compile_handoff as fixtures


@unittest.skipUnless(os.environ.get("OMNI_ANALYST_DMA_CHECKOUT"), "requires the matching DMA checkout")
class GuidedHandoff(unittest.TestCase):
    setUp = fixtures.HandoffTests.setUp

    def test_register_packet_with_guided_workflow(self):
        self.intake["dashboards"][0]["definition_gaps"] = [
            {"element_id": "tile-trend", "state_id": "default", "kind": "unseen_branch",
             "required_source": "optional branch definition", "reference": "fixture review"}]
        visual = fixtures.load("looker_visual")
        for path in self.paths:
            visual.verify_capture_files(fixtures.C.check_capture(path), path.parent)
        result = fixtures.handoff.export(self.intake, self.root / "packet", capture_paths=self.paths)
        repo = self.root / "source"
        repo.mkdir()
        script = (Path(os.environ["OMNI_ANALYST_DMA_CHECKOUT"]).resolve() /
                  "skills/data-model-accelerator/scripts/guided_workflow.py")
        # Isolated Python omits the script directory. Add only the explicitly selected first-party checkout.
        boot = ("import sys,runpy; from pathlib import Path; p=Path(sys.argv.pop(1)); "
                "sys.path.insert(0,str(p.parent)); runpy.run_path(str(p),run_name='__main__')")
        def guided(action, *arguments):
            return subprocess.run([sys.executable, "-I", "-S", "-B", "-c", boot, str(script), action,
                                   "--run", str(self.root / "dma"), "--no-render", *arguments],
                                  capture_output=True, check=True, text=True).stdout
        guided("start", "--repo", str(repo))
        status = guided("record-evidence", "--kind", "looker_compiled_sql_evidence", "--path", result["packet"])
        self.assertIn("2 observed, 1 unresolved, 3 outside scope", status)
        self.assertIn("1 open definition gap", status)
        self.assertIn(result["sha256"][:12], status)


if __name__ == "__main__":
    unittest.main()
