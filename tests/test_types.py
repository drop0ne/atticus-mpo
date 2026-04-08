"""tests/test_types.py — domain model unit tests."""
from __future__ import annotations

import pytest

from core.types import (
    ProgramSettings,
    ProviderConfig,
    ProviderName,
    Role,
    SecretStr,
    Speaker,
    Turn,
    settings_from_dict,
    settings_to_storable_dict,
)


class TestSecretStr:
    def test_repr_redacted(self) -> None:
        s = SecretStr("sk-supersecret")
        assert "supersecret" not in repr(s)
        assert "REDACTED" in repr(s)

    def test_str_redacted(self) -> None:
        s = SecretStr("sk-supersecret")
        assert "supersecret" not in str(s)

    def test_get_secret(self) -> None:
        s = SecretStr("sk-real")
        assert s.get_secret() == "sk-real"

    def test_bool_empty(self) -> None:
        assert not SecretStr("")
        assert SecretStr("x")

    def test_equality(self) -> None:
        assert SecretStr("abc") == SecretStr("abc")
        assert SecretStr("abc") != SecretStr("xyz")


class TestProviderConfig:
    def test_defaults(self) -> None:
        pc = ProviderConfig()
        assert pc.temperature == 0.7
        assert pc.top_p == 1.0
        assert pc.temperature_enabled is True
        assert pc.top_p_enabled is True

    def test_invalid_temperature(self) -> None:
        with pytest.raises(ValueError):
            ProviderConfig(temperature=3.0)

    def test_invalid_top_p(self) -> None:
        with pytest.raises(ValueError):
            ProviderConfig(top_p=1.5)

    def test_roundtrip(self) -> None:
        pc = ProviderConfig(temperature=0.5, top_p=0.9, temperature_enabled=False, top_p_enabled=True)
        assert ProviderConfig.from_dict(pc.to_dict()) == pc

    def test_app_config_uses_low_variance_defaults_for_provider_panels(self) -> None:
        cfg = ProgramSettings()
        assert cfg.openai_pcfg.temperature == 0.2
        assert cfg.anthropic_pcfg.temperature == 0.2
        assert cfg.gemini_pcfg.temperature == 0.2
        assert cfg.openai_pcfg.top_p_enabled is False
        assert cfg.anthropic_pcfg.top_p_enabled is False
        assert cfg.gemini_pcfg.top_p_enabled is False


class TestTurn:
    def test_construction(self) -> None:
        t = Turn(speaker=Speaker.USER, role=Role.USER, text="hello")
        assert t.text == "hello"
        assert t.token_count == 0

    def test_to_dict_uses_enum_values(self) -> None:
        t = Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="hi")
        d = t.to_dict()
        assert d["speaker"] == "openai"
        assert d["role"] == "assistant"

    def test_from_dict_roundtrip(self) -> None:
        t = Turn(speaker=Speaker.ANTHROPIC, role=Role.ASSISTANT, text="response", token_count=42)
        t2 = Turn.from_dict(t.to_dict())
        assert t2.speaker == t.speaker
        assert t2.role == t.role
        assert t2.text == t.text
        assert t2.token_count == t.token_count

    def test_from_dict_invalid_speaker(self) -> None:
        with pytest.raises(ValueError):
            Turn.from_dict({"speaker": "INVALID", "role": "assistant", "text": "hi"})


class TestProgramSettings:
    def test_openai_model_defaults_to_gpt54(self) -> None:
        cfg = ProgramSettings()
        assert cfg.openai_model == "gpt-5.4"

    def test_key_for(self) -> None:
        cfg = ProgramSettings(
            openai_key=SecretStr("oai"),
            anthropic_key=SecretStr("ant"),
            gemini_key=SecretStr("gem"),
        )
        assert cfg.key_for(ProviderName.OPENAI).get_secret() == "oai"
        assert cfg.key_for(ProviderName.ANTHROPIC).get_secret() == "ant"
        assert cfg.key_for(ProviderName.GEMINI).get_secret() == "gem"

    def test_storable_dict_contains_keys(self) -> None:
        cfg = ProgramSettings(openai_key=SecretStr("oai-key"))
        d = settings_to_storable_dict(cfg)
        assert d["openai_key"] == "oai-key"
        assert d["turn_policy"] == "bridge"
        assert d["fallback_provider"] == ""
        assert d["retry_failed_turn_once"] is False

    def test_keys_not_in_repr(self) -> None:
        cfg = ProgramSettings(openai_key=SecretStr("sk-verysecret"))
        assert "verysecret" not in repr(cfg)

    def test_config_roundtrip(self) -> None:
        cfg = ProgramSettings(
            openai_key=SecretStr("oai"),
            anthropic_key=SecretStr("ant"),
            gemini_key=SecretStr("gem"),
            openai_model="gpt-4o",
            max_output_tokens=800,
            stream=False,
        )
        d = settings_to_storable_dict(cfg)
        cfg2 = settings_from_dict(d)
        assert cfg2.openai_key.get_secret() == "oai"
        assert cfg2.gemini_key.get_secret() == "gem"
        assert cfg2.max_output_tokens == 800
        assert cfg2.stream is False

    def test_config_roundtrip_includes_turn_policy(self) -> None:
        cfg = ProgramSettings(
            turn_policy="critique",
            fallback_provider=ProviderName.GEMINI,
            retry_failed_turn_once=True,
        )
        d = settings_to_storable_dict(cfg)
        assert d["turn_policy"] == "critique"
        assert d["fallback_provider"] == "gemini"
        assert d["retry_failed_turn_once"] is True
        cfg2 = settings_from_dict(d)
        assert cfg2.turn_policy == "critique"
        assert cfg2.fallback_provider == ProviderName.GEMINI
        assert cfg2.retry_failed_turn_once is True


    def test_config_roundtrip_includes_enabled_providers(self) -> None:
        cfg = ProgramSettings(enabled_providers=("openai", "anthropic"))
        d = settings_to_storable_dict(cfg)
        assert d["enabled_providers"] == ["openai", "anthropic"]
        cfg2 = settings_from_dict(d)
        assert cfg2.enabled_providers == ("openai", "anthropic")

    def test_config_default_enabled_providers(self) -> None:
        cfg = ProgramSettings()
        assert cfg.enabled_providers == ("openai", "anthropic", "gemini")

    def test_settings_from_dict_missing_keys_uses_defaults(self) -> None:
        cfg = settings_from_dict({})
        assert cfg.openai_model == "gpt-5.4"
        assert cfg.max_output_tokens == 1200

    def test_settings_from_dict_bad_starter_falls_back(self) -> None:
        cfg = settings_from_dict({"starter_provider": "unknown_provider"})
        assert cfg.starter_provider == ProviderName.OPENAI


class TestProfileExportNoSecrets:
    """Tests for the config export pattern used by export_profile_no_secrets."""

    def test_storable_dict_keys_can_be_stripped(self) -> None:
        cfg = ProgramSettings(
            openai_key=SecretStr("sk-secret-oai"),
            anthropic_key=SecretStr("sk-secret-ant"),
            gemini_key=SecretStr("sk-secret-gem"),
            openai_model="gpt-4o-mini",
            objective="test objective",
        )
        profile = settings_to_storable_dict(cfg)
        # Strip secrets
        for key_field in ("openai_key", "anthropic_key", "gemini_key"):
            profile[key_field] = ""

        # Verify secrets are gone
        assert profile["openai_key"] == ""
        assert profile["anthropic_key"] == ""
        assert profile["gemini_key"] == ""

        # Verify non-secret fields are preserved
        assert profile["openai_model"] == "gpt-4o-mini"
        assert profile["objective"] == "test objective"

    def test_stripped_profile_reimports_with_empty_keys(self) -> None:
        cfg = ProgramSettings(
            openai_key=SecretStr("sk-secret"),
            openai_model="gpt-4o",
            turn_policy="critique",
        )
        profile = settings_to_storable_dict(cfg)
        for key_field in ("openai_key", "anthropic_key", "gemini_key"):
            profile[key_field] = ""

        # Reimport — keys should be empty, rest preserved
        reimported = settings_from_dict(profile)
        assert reimported.openai_key.get_secret() == ""
        assert reimported.openai_model == "gpt-4o"
        assert reimported.turn_policy == "critique"

    def test_profile_is_json_serializable(self) -> None:
        import json
        cfg = ProgramSettings(openai_key=SecretStr("sk-test"))
        profile = settings_to_storable_dict(cfg)
        for key_field in ("openai_key", "anthropic_key", "gemini_key"):
            profile[key_field] = ""
        # Should not raise
        serialized = json.dumps(profile, indent=2, ensure_ascii=False)
        assert isinstance(serialized, str)
        assert "sk-test" not in serialized


class TestProfileImport:
    """Tests for profile import behavior that preserves existing secrets."""

    def test_import_profile_preserves_keys_when_empty(self) -> None:
        current_cfg = ProgramSettings(
            openai_key=SecretStr("sk-oai"),
            anthropic_key=SecretStr("sk-ant"),
            gemini_key=SecretStr("sk-gem"),
        )
        raw = settings_to_storable_dict(
            ProgramSettings(
                openai_model="gpt-4o-mini",
                objective="Imported objective",
                turn_policy="single",
            )
        )
        raw["openai_key"] = ""
        raw["anthropic_key"] = ""
        raw["gemini_key"] = ""

        for key_field, current_key in (
            ("openai_key", current_cfg.openai_key.get_secret()),
            ("anthropic_key", current_cfg.anthropic_key.get_secret()),
            ("gemini_key", current_cfg.gemini_key.get_secret()),
        ):
            if not raw.get(key_field):
                raw[key_field] = current_key

        imported = settings_from_dict(raw)
        assert imported.openai_key.get_secret() == "sk-oai"
        assert imported.anthropic_key.get_secret() == "sk-ant"
        assert imported.gemini_key.get_secret() == "sk-gem"

    def test_import_profile_overwrites_non_secret_fields(self) -> None:
        current_cfg = ProgramSettings(
            openai_key=SecretStr("sk-oai"),
            objective="Old objective",
            openai_model="gpt-4o",
        )
        raw = settings_to_storable_dict(
            ProgramSettings(
                openai_model="gpt-4o-mini",
                objective="Imported objective",
                turn_policy="critique",
            )
        )
        raw["openai_key"] = ""
        if not raw.get("openai_key"):
            raw["openai_key"] = current_cfg.openai_key.get_secret()

        imported = settings_from_dict(raw)
        assert imported.openai_key.get_secret() == "sk-oai"
        assert imported.objective == "Imported objective"
        assert imported.openai_model == "gpt-4o-mini"
        assert imported.turn_policy == "critique"

    def test_import_profile_invalid_json_shape_uses_defaults(self) -> None:
        imported = settings_from_dict({})
        assert imported.openai_key.get_secret() == ""
        assert imported.openai_model == "gpt-5.4"
        assert imported.turn_policy == "bridge"
