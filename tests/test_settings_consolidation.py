"""
tests/test_settings_consolidation.py

Regression tests for the settings consolidation refactor:
- Settings dialog is the sole authoritative settings path
- Ollama timeout is configurable and defaults are preserved
- Config backward compatibility for older files missing new keys
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from core.types import ProgramSettings, settings_from_dict, settings_to_storable_dict

# ── 1. Sole Authority ──────────────────────────────────────────────────────


class TestSoleSettingsAuthority:
    """Settings dialog is the only canonical settings path."""

    def test_dod_overlay_removed_from_app(self) -> None:
        """_open_dod_overlay must no longer exist in ui/app.py."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "_open_dod_overlay" not in src

    def test_conversation_setup_opens_settings(self) -> None:
        """Conversation Setup button must point to _open_settings."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "command=self._open_settings" in src

    def test_settings_dialog_has_objective(self) -> None:
        """Settings dialog must have a multi-line objective editor."""
        with open("ui/settings_dialog.py", encoding="utf-8") as f:
            src = f.read()
        assert "Session Goal" in src or "Objective" in src
        assert "_txt_objective" in src

    def test_settings_dialog_has_ollama_timeout(self) -> None:
        """Settings dialog must have an Ollama timeout control."""
        with open("ui/settings_dialog.py", encoding="utf-8") as f:
            src = f.read()
        assert "_draft_ollama_timeout_var" in src
        assert "Ollama timeout" in src


# ── 2. Backward Compatibility ──────────────────────────────────────────────


class TestBackwardCompatibility:
    """Older config files missing new keys load safely."""

    def test_empty_dict_returns_default_timeout(self) -> None:
        cfg = settings_from_dict({})
        assert cfg.ollama_timeout_seconds == 360.0

    def test_old_config_without_timeout_loads(self) -> None:
        """Config dict without ollama_timeout_seconds uses default."""
        raw = settings_to_storable_dict(ProgramSettings())
        del raw["ollama_timeout_seconds"]
        cfg = settings_from_dict(raw)
        assert cfg.ollama_timeout_seconds == 360.0

    def test_invalid_timeout_value_falls_back(self) -> None:
        cfg = settings_from_dict({"ollama_timeout_seconds": "not_a_number"})
        assert cfg.ollama_timeout_seconds == 360.0

    def test_custom_timeout_round_trips(self) -> None:
        cfg = ProgramSettings(ollama_timeout_seconds=120.0)
        raw = settings_to_storable_dict(cfg)
        restored = settings_from_dict(raw)
        assert restored.ollama_timeout_seconds == 120.0

    def test_storable_dict_includes_timeout(self) -> None:
        raw = settings_to_storable_dict(ProgramSettings())
        assert "ollama_timeout_seconds" in raw
        assert raw["ollama_timeout_seconds"] == 360.0


# ── 3. Ollama Timeout Behavior ─────────────────────────────────────────────


class TestOllamaTimeoutWiring:
    """Timeout value flows from ProgramSettings to OllamaProvider."""

    def test_default_timeout_preserved(self) -> None:
        from providers.ollama_provider import OllamaProvider
        provider = OllamaProvider("http://localhost:11434")
        assert provider._timeout_seconds == 360.0

    def test_custom_timeout_accepted(self) -> None:
        from providers.ollama_provider import OllamaProvider
        provider = OllamaProvider("http://localhost:11434", timeout_seconds=120.0)
        assert provider._timeout_seconds == 120.0

    def test_stream_read_timeout_unchanged(self) -> None:
        from providers.ollama_provider import _STREAM_READ_TIMEOUT
        assert _STREAM_READ_TIMEOUT == 120.0

    @patch("providers.ollama_provider.httpx.post")
    def test_sync_timeout_uses_instance_value(self, mock_post: MagicMock) -> None:
        """generate() must use self._timeout_seconds for sync requests."""
        from core.types import ProviderConfig, Speaker, Turn
        from providers.ollama_provider import OllamaProvider

        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "message": {"content": "Hello"},
            "eval_count": 5,
        }
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        provider = OllamaProvider("http://localhost:11434", timeout_seconds=90.0)
        provider.generate(
            model="gemma3:2b",
            system_prompt="",
            transcript=[Turn(speaker=Speaker.USER, role="user", text="Hi", token_count=1)],
            objective="",
            max_output_tokens=100,
            context_turns=5,
            provider_config=ProviderConfig(),
        )
        # Verify the timeout passed to httpx.post
        call_kwargs = mock_post.call_args
        assert call_kwargs.kwargs.get("timeout") == 90.0 or call_kwargs[1].get("timeout") == 90.0

    def test_registry_forwards_timeout(self) -> None:
        """create_provider passes timeout to OllamaProvider."""
        from core.types import SecretStr
        from providers.model_catalog import ModelCatalogService
        from providers.ollama_provider import OllamaProvider
        from providers.registry import create_provider

        catalog = ModelCatalogService()
        from core.types import ProviderName
        option = catalog.get_model_option(ProviderName.OLLAMA, "gemma3:2b")

        with patch("providers.registry.OllamaProvider") as mock_cls:
            mock_cls.return_value = MagicMock(spec=OllamaProvider)
            create_provider(
                SecretStr("http://localhost:11434"),
                option,
                ollama_timeout_seconds=180.0,
            )
            mock_cls.assert_called_once_with(
                "http://localhost:11434", timeout_seconds=180.0,
            )


# ── 4. Provider Profiles Seam (Patch 8) ──────────────────────────────────


class TestProviderProfilesField:
    """ProgramSettings.provider_profiles round-trips through serialization."""

    def test_default_is_empty_tuple(self) -> None:
        from core.types import ProgramSettings
        cfg = ProgramSettings()
        assert cfg.provider_profiles == ()

    def test_roundtrip_through_serialization(self) -> None:
        from core.types import ProgramSettings, settings_from_dict, settings_to_storable_dict
        cfg = ProgramSettings(provider_profiles=("profile_a", "profile_b"))
        raw = settings_to_storable_dict(cfg)
        assert raw["provider_profiles"] == ["profile_a", "profile_b"]
        restored = settings_from_dict(raw)
        assert restored.provider_profiles == ("profile_a", "profile_b")

    def test_missing_field_defaults_empty(self) -> None:
        from core.types import settings_from_dict
        cfg = settings_from_dict({})
        assert cfg.provider_profiles == ()
