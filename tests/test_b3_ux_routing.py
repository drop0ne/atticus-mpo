"""
tests/test_b3_ux_routing.py

Sprint B3 -- Tests for UX polish, profile selection, and meta-routing hook.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from core.provider_contract import Message, ProviderRequest, TaskType
from core.types import ProviderName, Speaker, speaker_for_provider
from providers.gemma4_profiles import GEMMA4_PROFILES
from providers.registry import PROVIDER_CAPABILITIES, get_capabilities
from services.meta_routing import (
    RoutingDecision,
    build_routing_request,
    execute_routing_hook,
    parse_routing_response,
)


# -- 1. UI/Config Tests ---------------------------------------------------


class TestOllamaUiWiring:
    """Verify Ollama Tk variables and color tag exist in ui/app.py source."""

    def test_ollama_tag_color_configured(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert '("ollama", "#ff6600")' in src

    def test_ollama_send_button_in_button_row(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert '"→ Ollama"' in src

    def test_send_to_ollama_method_exists(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "def send_to_ollama(self)" in src

    def test_ollama_endpoint_var_exists(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "self.ollama_endpoint_var" in src

    def test_settings_dialog_has_ollama_model_row(self) -> None:
        with open("ui/settings_dialog.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert '"Ollama model"' in src

    def test_settings_dialog_has_ollama_starter(self) -> None:
        with open("ui/settings_dialog.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert '"ollama"' in src
        assert "ollama" in src  # in starter/fallback combobox values


# -- 2. Profile Selection Tests -------------------------------------------


class TestProfileSelection:
    def test_gemma4_profiles_have_display_names(self) -> None:
        for p in GEMMA4_PROFILES:
            assert p.display_name, f"Profile {p.profile_id} has no display name"
            assert "Gemma" in p.display_name

    def test_gemma4_profiles_under_ollama(self) -> None:
        for p in GEMMA4_PROFILES:
            assert p.provider_id == "ollama"

    def test_ollama_catalog_has_display_names(self) -> None:
        from providers.model_catalog import ModelCatalogService
        svc = ModelCatalogService()
        result = svc.get_fallback_models(ProviderName.OLLAMA)
        assert len(result.models) >= 4
        for opt in result.models:
            assert opt.display_name
            assert "local" in opt.display_name.lower()

    def test_ollama_capabilities_include_local(self) -> None:
        caps = get_capabilities(ProviderName.OLLAMA)
        assert caps.local_execution is True


# -- 3. Meta-Routing Hook Tests -------------------------------------------


class TestMetaRoutingHook:
    def test_build_routing_request_is_valid(self) -> None:
        req = build_routing_request("test context", model_id="gemma3:2b")
        assert isinstance(req, ProviderRequest)
        assert req.task_type == TaskType.ROUTE_VOTE
        assert req.stream is False
        assert len(req.messages) == 1
        assert req.messages[0].role == "user"
        assert req.metadata.get("internal") is True

    def test_parse_routing_response_structured(self) -> None:
        raw = "PROVIDER: openai\nCONFIDENCE: 0.85\nSUMMARY: Best for code tasks"
        decision = parse_routing_response(raw)
        assert decision.suggested_provider == "openai"
        assert decision.confidence == 0.85
        assert "code" in decision.summary.lower()

    def test_parse_routing_response_empty(self) -> None:
        decision = parse_routing_response("")
        assert decision.suggested_provider == ""
        assert decision.confidence == 0.0

    def test_parse_confidence_clamped(self) -> None:
        raw = "PROVIDER: gemini\nCONFIDENCE: 1.5\nSUMMARY: test"
        decision = parse_routing_response(raw)
        assert decision.confidence == 1.0

    @patch("providers.ollama_provider.httpx.post")
    def test_execute_hook_calls_generate(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        raw = "PROVIDER: anthropic" + chr(10) + "CONFIDENCE: 0.9" + chr(10) + "SUMMARY: reasoning task"
        mock_resp.json.return_value = {
            "message": {"content": raw},
            "eval_count": 10, "done_reason": "stop",
        }
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        decision = execute_routing_hook("summarize this", model_id="gemma3:2b")
        assert decision.success is True
        assert decision.suggested_provider == "anthropic"

    @patch("providers.ollama_provider.httpx.post")
    def test_execute_hook_handles_failure(self, mock_post: MagicMock) -> None:
        from core.errors import ProviderError
        mock_post.side_effect = Exception("no ollama")

        decision = execute_routing_hook("test")
        assert decision.success is False
        assert decision.error is not None

    def test_hook_does_not_import_conversation_service(self) -> None:
        """CRITICAL: meta_routing must NOT depend on ConversationService."""
        with open("services/meta_routing.py", "r", encoding="utf-8") as f:
            lines = [l for l in f.readlines() if not l.strip().startswith("#") and not l.strip().startswith('"""') and "ISOLATION" not in l and "Does NOT" not in l]
        code = "".join(lines)
        assert "from services.conversation_service" not in code
        assert "import ConversationService" not in code

    def test_hook_does_not_import_transcript_manager(self) -> None:
        """CRITICAL: meta_routing must NOT depend on TranscriptManager."""
        with open("services/meta_routing.py", "r", encoding="utf-8") as f:
            lines = [l for l in f.readlines() if not l.strip().startswith("#") and not l.strip().startswith('"""') and "ISOLATION" not in l and "Does NOT" not in l]
        code = "".join(lines)
        assert "from services.transcript_manager" not in code
        assert "import TranscriptManager" not in code

    def test_hook_does_not_call_add_turn(self) -> None:
        """CRITICAL: meta_routing must NOT call add_user_turn or add_system_turn."""
        with open("services/meta_routing.py", "r", encoding="utf-8") as f:
            lines = [l for l in f.readlines() if not l.strip().startswith("#") and not l.strip().startswith("- ") and "ISOLATION" not in l and "Does NOT" not in l]
        code = "".join(lines)
        assert "add_user_turn" not in code
        assert "add_system_turn" not in code
        assert ".begin_stream(" not in code
        assert ".finalize_stream(" not in code


# -- 4. Non-Regression ---------------------------------------------------


class TestNonRegression:
    def test_openai_caps(self) -> None:
        assert get_capabilities(ProviderName.OPENAI).supports_streaming is True

    def test_anthropic_caps(self) -> None:
        assert get_capabilities(ProviderName.ANTHROPIC).supports_streaming is True

    def test_gemini_caps(self) -> None:
        assert get_capabilities(ProviderName.GEMINI).supports_json_mode is True

    def test_speaker_mapping_unchanged(self) -> None:
        assert speaker_for_provider(ProviderName.OPENAI) == Speaker.OPENAI
        assert speaker_for_provider(ProviderName.ANTHROPIC) == Speaker.ANTHROPIC
        assert speaker_for_provider(ProviderName.GEMINI) == Speaker.GEMINI
        assert speaker_for_provider(ProviderName.OLLAMA) == Speaker.OLLAMA
