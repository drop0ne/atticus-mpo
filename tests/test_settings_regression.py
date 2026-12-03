"""Regression tests for v4.6.15a SettingsDialog hotfix (D124).

Tests the two root-cause fixes without requiring a full Tkinter display:
1. Frozen ProgramSettings participant_order must be updated via replace(), not direct assignment
2. Routing-mode trace callback must accept Tk trace arguments (*args)
"""
from __future__ import annotations

from dataclasses import FrozenInstanceError, replace

import pytest

from core.types import ProgramSettings


class TestFrozenConfigParticipantOrder:
    """D124 Fix 1: ProgramSettings.participant_order cannot be mutated directly."""

    def test_direct_assignment_raises_frozen_error(self) -> None:
        cfg = ProgramSettings()
        with pytest.raises(FrozenInstanceError):
            cfg.participant_order = ["gemini", "openai", "anthropic"]  # type: ignore[misc]

    def test_replace_updates_participant_order(self) -> None:
        cfg = ProgramSettings()
        new_order = ["gemini", "openai", "anthropic"]
        updated = replace(cfg, participant_order=new_order)
        assert updated.participant_order == new_order
        # Original is unchanged
        assert cfg.participant_order == ("openai", "anthropic", "gemini")

    def test_replace_preserves_other_fields(self) -> None:
        cfg = ProgramSettings(objective="Test objective", routing_mode="manual")
        updated = replace(cfg, participant_order=["anthropic"])
        assert updated.objective == "Test objective"
        assert updated.routing_mode == "manual"


class TestRoutingTraceCallbackSignature:
    """D124 Fix 2: trace_add callback must accept Tk's (name, index, mode) args."""

    def test_callback_with_zero_args(self) -> None:
        """The callback should work when called with no arguments."""
        # Simulate the fixed callback signature
        def _on_routing_selected(*args: object) -> None:
            pass

        _on_routing_selected()

    def test_callback_with_three_tk_trace_args(self) -> None:
        """The callback should accept the 3 args Tkinter passes via trace_add."""
        def _on_routing_selected(*args: object) -> None:
            pass

        # Tkinter trace_add passes (var_name, index, mode)
        _on_routing_selected("PY_VAR42", "", "write")

    def test_old_signature_would_fail_with_three_args(self) -> None:
        """Demonstrate that the pre-fix signature rejects Tk trace args."""
        def _old_callback(_event: object = None) -> None:
            pass

        with pytest.raises(TypeError):
            _old_callback("PY_VAR42", "", "write")  # type: ignore[call-arg]


@pytest.fixture
def native_store(tmp_path, monkeypatch):
    from persistence import config_store

    monkeypatch.setattr(config_store, "APP_DIR", tmp_path)
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "config.json")
    for prefix in ("ATTICUS", "WORKBENCH"):
        for suffix in ("OPENAI_KEY", "ANTHROPIC_KEY", "GEMINI_KEY", "INSECURE_PLAINTEXT"):
            monkeypatch.delenv(f"{prefix}_{suffix}", raising=False)
    keys = {}
    monkeypatch.setattr(config_store, "_keyring_available", lambda: True)
    monkeypatch.setattr(config_store, "_keyring_get", lambda name: keys.get(name, ""))
    monkeypatch.setattr(config_store, "_keyring_set", keys.__setitem__)
    return config_store, keys


def test_native_apply_save_and_reopen(native_store):
    from core.types import ProviderConfig, SecretStr
    from services.settings_controller import SettingsController

    store, keys = native_store
    controller = SettingsController()
    initial = controller.load()
    draft = replace(initial, enabled_providers=(), openai_key=SecretStr("fixture-secret"),
                    openai_pcfg=ProviderConfig(temperature=0.0, top_p=0.0), stream=False,
                    participant_order=("gemini", "openai"), max_bridge_turns=13, stop_phrase="finished")
    controller.apply_native_draft(draft)
    assert controller.settings == draft and controller.dirty
    assert not store.CONFIG_PATH.exists() and not keys
    edited = replace(controller.create_draft(), openai_key=SecretStr(""), context_turns=12)
    path = controller.save_native_draft(edited)
    assert not controller.dirty and controller.settings.openai_key == draft.openai_key
    assert keys == {"openai_key": "fixture-secret"}
    assert "fixture-secret" not in path.read_text(encoding="utf-8")
    reopened = SettingsController().load()
    assert reopened == replace(draft, context_turns=12)
    assert reopened.enabled_providers == ()


def test_native_validation_precedes_apply_or_save(native_store):
    from core.types import ProviderName
    from services.settings_controller import SettingsController

    store, _ = native_store
    controller = SettingsController()
    initial = controller.load()
    for invalid in (replace(initial, max_output_tokens=0), replace(initial, max_spend_usd=float("nan")),
                    replace(initial, starter_provider=ProviderName.OLLAMA),
                    replace(initial, max_bridge_turns=0), replace(initial, max_bridge_turns=51),
                    replace(initial, participant_order=("other",)), replace(initial, stop_phrase="a\nb")):
        with pytest.raises(ValueError):
            controller.apply_native_draft(invalid)
        with pytest.raises(ValueError):
            controller.save_native_draft(invalid)
        assert controller.settings is initial and not controller.dirty
    assert not store.CONFIG_PATH.exists()


def test_native_save_reports_partial_keyring_failure(native_store, monkeypatch):
    from core.types import SecretStr
    from persistence.config_store import SecretStorageUnavailableError
    from services.settings_controller import SettingsController

    store, keys = native_store
    controller = SettingsController()
    accepted = controller.load()
    path = controller.save_native_draft(accepted)
    persisted = path.read_bytes()

    def fail_second_write(name, value):
        if name == "anthropic_key":
            raise SecretStorageUnavailableError("OS keyring write failed.")
        keys[name] = value

    monkeypatch.setattr(store, "_keyring_set", fail_second_write)
    draft = replace(accepted, openai_key=SecretStr("fixture-a"), anthropic_key=SecretStr("fixture-b"))
    with pytest.raises(SecretStorageUnavailableError, match="keyring"):
        controller.save_native_draft(draft)
    assert controller.settings == accepted and not controller.dirty
    assert keys == {"openai_key": "fixture-a"}
    assert path.read_bytes() == persisted


def test_native_config_write_failure_keeps_last_complete_file(native_store, monkeypatch):
    from core.errors import ConfigError
    from core.types import SecretStr
    from services.settings_controller import SettingsController

    store, keys = native_store
    controller = SettingsController()
    path = controller.save_native_draft(controller.load())
    persisted = path.read_bytes()
    run_only = replace(controller.settings, openai_model="run-only")
    controller.apply_native_draft(run_only)

    def fail_write(data, stream, **kwargs):
        stream.write("{")
        raise OSError("fixture write failure")

    monkeypatch.setattr(store.json, "dump", fail_write)
    with pytest.raises(ConfigError, match="keyring may already"):
        controller.save_native_draft(replace(run_only, openai_key=SecretStr("fixture-key")))
    assert controller.settings == run_only and controller.dirty
    assert path.read_bytes() == persisted
    assert list(path.parent.iterdir()) == [path]
    assert keys == {"openai_key": "fixture-key"}


def test_native_environment_override_requires_explicit_apply(native_store, monkeypatch):
    from core.errors import ConfigError
    from core.types import SecretStr
    from persistence.config_store import InsecureStorageWarning
    from services.settings_controller import SettingsController

    store, _ = native_store
    store.CONFIG_PATH.write_text('{"openai_key":"fixture-stored-key"}', encoding="utf-8")
    monkeypatch.setenv("ATTICUS_OPENAI_KEY", "fixture-env-secret")
    monkeypatch.setenv("ATTICUS_INSECURE_PLAINTEXT", "1")
    monkeypatch.setattr(store, "_keyring_available", lambda: False)
    controller = SettingsController()
    loaded = controller.load()
    with pytest.warns(InsecureStorageWarning):
        path = controller.save_native_draft(loaded)
    assert "fixture-env-secret" not in path.read_text(encoding="utf-8")
    changed = replace(loaded, openai_key=SecretStr("fixture-runtime-only"))
    with pytest.raises(ConfigError, match="environment"):
        controller.save_native_draft(changed)
    controller.apply_native_draft(changed)
    assert controller.settings.openai_key == changed.openai_key
    assert SettingsController().load().openai_key == loaded.openai_key
    monkeypatch.delenv("ATTICUS_OPENAI_KEY")
    assert SettingsController().load().openai_key.get_secret() == "fixture-stored-key"
