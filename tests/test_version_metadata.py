"""tests/test_version_metadata.py — release metadata consistency guards."""
from __future__ import annotations

import tomllib
from pathlib import Path

import __init__ as atticus_root
from core.types import APP_VERSION


def _project_version() -> str:
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    project = data.get("project")
    assert isinstance(project, dict)
    value = project.get("version")
    assert isinstance(value, str)
    return value


def test_app_version_matches_pyproject_version() -> None:
    project_version = _project_version()
    assert f"v{project_version}" == APP_VERSION


def test_root_module_versions_match_pyproject_version() -> None:
    project_version = _project_version()
    assert project_version == atticus_root.__version__
    assert f"v{project_version}" == atticus_root.APP_VERSION


def test_version_is_canonical_pep_440() -> None:
    from packaging.version import Version

    value = _project_version()
    assert str(Version(value)) == value


def test_cli_version_uses_runtime_without_opening_a_desktop(tmp_path, monkeypatch, capsys) -> None:
    import sys
    from unittest.mock import patch

    import pytest

    import main

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["atticus", "--version"])
    with (
        patch("persistence.path_migration.ensure_atticus_dir", side_effect=AssertionError("opened profile")),
        pytest.raises(SystemExit) as exit_info,
    ):
        main.main()
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"ATTICUS {APP_VERSION}"


def test_version_gate_compares_to_base_and_detects_program_changes(tmp_path) -> None:
    import shutil
    import subprocess
    import sys

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    script = tmp_path / "scripts" / "check_build_version.py"
    script.parent.mkdir()
    shutil.copyfile(Path(__file__).resolve().parents[1] / "scripts" / script.name, script)

    def check():
        return subprocess.run([sys.executable, str(script), base], cwd=tmp_path, capture_output=True, text=True)

    project = tmp_path / "pyproject.toml"
    initial = '[project]\nversion = "5.1.0b9"\n'
    project.write_text(initial, encoding="utf-8")
    entry = tmp_path / "main.py"
    entry.write_text("print('old')\n", encoding="utf-8")
    git("init", "-q")
    git("add", ".")
    git("-c", "user.name=fixture", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
        "commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "README.md").write_text("Docs update\n", encoding="utf-8")
    git("add", "ui/README.md")
    project.write_text(initial + "[tool.pytest.ini_options]\ntestpaths = ['tests']\n", encoding="utf-8")
    assert check().returncode == 0
    entry.rename(tmp_path / "launcher.py")
    git("add", "-A")
    rejected = check()
    assert rejected.returncode == 1 and "must advance" in rejected.stderr
    project.write_text(initial.replace("b9", "b10"), encoding="utf-8")
    assert check().returncode == 0
