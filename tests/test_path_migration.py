"""Tests for canonical path migration into ~/.atticus/."""
from __future__ import annotations

from pathlib import Path

from persistence.path_migration import ensure_atticus_dir


def _bind_home(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("persistence.path_migration._home_dir", lambda: tmp_path)


def test_fresh_install_creates_atticus_dir(tmp_path: Path, monkeypatch) -> None:
    _bind_home(monkeypatch, tmp_path)
    atticus_dir = ensure_atticus_dir()
    assert atticus_dir == tmp_path / ".atticus"
    assert atticus_dir.exists()
    assert atticus_dir.is_dir()


def test_legacy_dir_migrated_to_atticus(tmp_path: Path, monkeypatch) -> None:
    _bind_home(monkeypatch, tmp_path)
    legacy = tmp_path / ".dual_llm_workbench"
    legacy.mkdir()
    (legacy / "config.json").write_text('{"x": 1}', encoding="utf-8")

    atticus_dir = ensure_atticus_dir()

    assert atticus_dir == tmp_path / ".atticus"
    assert (atticus_dir / "config.json").read_text(encoding="utf-8") == '{"x": 1}'
    assert (atticus_dir / ".migrated_from_workbench").exists()


def test_migration_does_not_rerun_when_marker_exists(tmp_path: Path, monkeypatch) -> None:
    _bind_home(monkeypatch, tmp_path)
    atticus_dir = tmp_path / ".atticus"
    legacy = tmp_path / ".dual_llm_workbench"
    atticus_dir.mkdir()
    legacy.mkdir()
    (atticus_dir / ".migrated_from_workbench").write_text("done\n", encoding="utf-8")
    (atticus_dir / "config.json").write_text('{"canonical": true}', encoding="utf-8")
    (legacy / "config.json").write_text('{"legacy": true}', encoding="utf-8")

    resolved = ensure_atticus_dir()

    assert resolved == atticus_dir
    assert (atticus_dir / "config.json").read_text(encoding="utf-8") == '{"canonical": true}'


def test_migration_preserves_legacy_dir(tmp_path: Path, monkeypatch) -> None:
    _bind_home(monkeypatch, tmp_path)
    legacy = tmp_path / ".dual_llm_workbench"
    legacy.mkdir()
    (legacy / "app.log").write_text("legacy log", encoding="utf-8")

    ensure_atticus_dir()

    assert legacy.exists()
    assert (legacy / "app.log").read_text(encoding="utf-8") == "legacy log"


def test_atticus_dir_already_exists_no_migration(tmp_path: Path, monkeypatch) -> None:
    _bind_home(monkeypatch, tmp_path)
    atticus_dir = tmp_path / ".atticus"
    legacy = tmp_path / ".dual_llm_workbench"
    atticus_dir.mkdir()
    legacy.mkdir()
    (atticus_dir / "config.json").write_text('{"atticus": true}', encoding="utf-8")
    (legacy / "config.json").write_text('{"legacy": true}', encoding="utf-8")

    resolved = ensure_atticus_dir()

    assert resolved == atticus_dir
    assert (atticus_dir / "config.json").read_text(encoding="utf-8") == '{"atticus": true}'
    assert not (atticus_dir / ".migrated_from_workbench").exists()
