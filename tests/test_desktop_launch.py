"""The source and installed launchers must initialize only the selected toolkit."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


def test_launch_from_wrapper_location_preserves_legacy_profile(tmp_path: Path) -> None:
    pytest.importorskip("PySide6")
    source = Path(__file__).resolve().parents[1]
    legacy = tmp_path / ".dual_llm_workbench"
    legacy.mkdir()
    (legacy / "config.json").write_text('{"objective": "legacy objective"}', encoding="utf-8")
    # A console-script wrapper starts in bin/ (or Scripts/ on Windows). Let the
    # real window start and close on the first tick of a real offscreen event loop.
    script = """
import sys
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

import main

class RejectTk:
    def find_spec(self, name, *args):
        if name == "tkinter":
            raise AssertionError("Qt tried to load Tk")
        return None

sys.meta_path.insert(0, RejectTk())
sys.argv = [str(Path.cwd() / "bin" / "atticus"), "--qt"]
original_exec = QApplication.exec
def close_after_start():
    QTimer.singleShot(0, QApplication.instance().quit)
    return original_exec()
with patch.object(Path, "home", return_value=Path.cwd()), patch.object(QApplication, "exec", staticmethod(close_after_start)):
    assert main.main() == 0
assert "ui.app" not in sys.modules and "tkinter" not in sys.modules
assert (Path.cwd() / ".atticus" / "config.json").read_text() == '{"objective": "legacy objective"}'
"""
    env = {**os.environ, "PYTHONPATH": str(source), "QT_QPA_PLATFORM": "offscreen"}
    subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env=env, check=True)
