"""
tests/test_secrets.py
─────────────────────
Tests for P1 secrets storage hardening.
Covers: key resolution order, opt-in plaintext gate,
SecretStorageUnavailableError, InsecureStorageWarning, key_storage_status().
"""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest

from core.types import ProgramSettings, SecretStr
from persistence.config_store import (
    InsecureStorageWarning,
    SecretStorageUnavailableError,
    key_storage_status,
    load_config,
    save_config,
)

# ─────────────────────────── fixtures ────────────────────────────────────────

@pytest.fixture(autouse=True)
def isolate_app_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect APP_DIR and CONFIG_PATH to a tmp directory for every test."""
    import persistence.config_store as cs
    new_dir = tmp_path / ".atticus"
    new_dir.mkdir()
    monkeypatch.setattr(cs, "APP_DIR", new_dir)
    monkeypatch.setattr(cs, "CONFIG_PATH", new_dir / "config.json")
    # Ensure keyring is NOT available in tests (avoid machine-state pollution)
    monkeypatch.setattr(cs, "_keyring_available", lambda: False)
    # Ensure insecure plaintext is NOT active by default
    monkeypatch.delenv("ATTICUS_INSECURE_PLAINTEXT", raising=False)
    monkeypatch.delenv("WORKBENCH_INSECURE_PLAINTEXT", raising=False)
    monkeypatch.delenv("ATTICUS_OPENAI_KEY", raising=False)
    monkeypatch.delenv("WORKBENCH_OPENAI_KEY", raising=False)
    monkeypatch.delenv("ATTICUS_ANTHROPIC_KEY", raising=False)
    monkeypatch.delenv("WORKBENCH_ANTHROPIC_KEY", raising=False)


# ─────────────────────────── load_config ─────────────────────────────────────

class TestLoadConfig:
    def test_returns_empty_keys_with_no_sources(self) -> None:
        cfg = load_config()
        assert not cfg.openai_key
        assert not cfg.anthropic_key

    def test_env_var_takes_precedence(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WORKBENCH_OPENAI_KEY", "env-oai-key")
        monkeypatch.setenv("WORKBENCH_ANTHROPIC_KEY", "env-ant-key")
        cfg = load_config()
        assert cfg.openai_key.get_secret() == "env-oai-key"
        assert cfg.anthropic_key.get_secret() == "env-ant-key"

    def test_atticus_env_alias_takes_precedence(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WORKBENCH_OPENAI_KEY", "legacy-key")
        monkeypatch.setenv("ATTICUS_OPENAI_KEY", "atticus-key")
        cfg = load_config()
        assert cfg.openai_key.get_secret() == "atticus-key"

    def test_plaintext_key_dropped_without_insecure_flag(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Key in JSON is dropped silently when WORKBENCH_INSECURE_PLAINTEXT is not set."""
        import persistence.config_store as cs
        config_path = cs.CONFIG_PATH
        data = {"openai_key": "plaintext-key", "anthropic_key": ""}
        config_path.write_text(json.dumps(data), encoding="utf-8")

        cfg = load_config()
        assert not cfg.openai_key  # dropped

    def test_plaintext_key_loaded_with_insecure_flag(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import persistence.config_store as cs
        config_path = cs.CONFIG_PATH
        data = {"openai_key": "plaintext-key", "anthropic_key": ""}
        config_path.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setenv("WORKBENCH_INSECURE_PLAINTEXT", "1")

        cfg = load_config()
        assert cfg.openai_key.get_secret() == "plaintext-key"

    def test_non_key_config_always_loaded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import persistence.config_store as cs
        data = {"openai_key": "", "anthropic_key": "", "openai_model": "my-custom-model"}
        cs.CONFIG_PATH.write_text(json.dumps(data), encoding="utf-8")
        cfg = load_config()
        assert cfg.openai_model == "my-custom-model"


# ─────────────────────────── save_config ─────────────────────────────────────

class TestSaveConfig:
    def test_raises_when_no_storage_available_and_key_present(self) -> None:
        cfg = ProgramSettings(openai_key=SecretStr("sk-mykey"))
        with pytest.raises(SecretStorageUnavailableError) as exc_info:
            save_config(cfg)
        assert "sk-mykey" not in str(exc_info.value)
        assert "sk-mykey" not in exc_info.value.message

    def test_saves_non_key_fields_even_when_key_storage_unavailable(self) -> None:
        import persistence.config_store as cs
        cfg = ProgramSettings(openai_key=SecretStr("sk-mykey"), openai_model="custom-model")
        import contextlib
        with contextlib.suppress(SecretStorageUnavailableError):
            save_config(cfg)
        # Non-key fields should be written
        saved = json.loads(cs.CONFIG_PATH.read_text(encoding="utf-8"))
        assert saved["openai_model"] == "custom-model"
        assert saved["openai_key"] == ""  # key scrubbed

    def test_insecure_mode_writes_key_and_issues_warning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import persistence.config_store as cs
        monkeypatch.setenv("WORKBENCH_INSECURE_PLAINTEXT", "1")
        cfg = ProgramSettings(openai_key=SecretStr("sk-insecure"))

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            save_config(cfg)

        assert any(issubclass(w.category, InsecureStorageWarning) for w in caught)
        saved = json.loads(cs.CONFIG_PATH.read_text(encoding="utf-8"))
        assert saved["openai_key"] == "sk-insecure"

    def test_insecure_mode_sets_restrictive_permissions(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """chmod 600 is applied on POSIX (skipped on Windows)."""
        import platform
        import stat
        if platform.system() == "Windows":
            pytest.skip("chmod not applicable on Windows")

        import persistence.config_store as cs
        monkeypatch.setenv("WORKBENCH_INSECURE_PLAINTEXT", "1")
        cfg = ProgramSettings(openai_key=SecretStr("sk-perm-test"))

        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            save_config(cfg)

        mode = cs.CONFIG_PATH.stat().st_mode
        assert not (mode & stat.S_IRGRP)  # group read off
        assert not (mode & stat.S_IROTH)  # other read off

    def test_no_key_no_error_when_keys_are_empty(self) -> None:
        """save_config does not raise when no keys are present."""
        cfg = ProgramSettings()  # empty keys
        path = save_config(cfg)
        assert path.exists()

    def test_error_message_never_contains_key(self) -> None:
        cfg = ProgramSettings(openai_key=SecretStr("sk-supersecret"))
        try:
            save_config(cfg)
        except SecretStorageUnavailableError as exc:
            assert "supersecret" not in exc.message
            assert "supersecret" not in exc.detail


# ─────────────────────────── key_storage_status ──────────────────────────────

class TestKeyStorageStatus:
    def test_returns_session_only_when_no_storage(self) -> None:
        status = key_storage_status()
        assert "session-only" in status["source"]

    def test_reflects_insecure_mode(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WORKBENCH_INSECURE_PLAINTEXT", "1")
        status = key_storage_status()
        assert "insecure" in status["source"].lower()
        assert status["insecure_mode"] == "True"

    def test_reflects_env_var_source(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WORKBENCH_OPENAI_KEY", "x")
        monkeypatch.setenv("WORKBENCH_ANTHROPIC_KEY", "y")
        status = key_storage_status()
        assert "environment" in status["source"]
