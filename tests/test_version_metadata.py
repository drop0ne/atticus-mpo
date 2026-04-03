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
