"""Owned temporary project roots for fixtures that bypass analyst_project.init."""
import importlib.util
import os
from pathlib import Path
import tempfile


def private_project(test):
    parent = tempfile.TemporaryDirectory()
    test.addCleanup(parent.cleanup)
    root = Path(parent.name).resolve() / 'private project'
    if os.name == 'nt':
        path = Path(__file__).resolve().parents[1] / 'skills/omni-artifact-accelerator/scripts/windows_files.py'
        spec = importlib.util.spec_from_file_location('fixture_windows_files', path)
        windows = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(windows)
        windows.mkdir_private(root)
        return windows.check_private_project(root)
    root.mkdir(mode=0o700)
    return root
