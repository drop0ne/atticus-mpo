"""
tests/test_b3_ollama_compliance.py
Sprint B3.1 -- Ollama dynamic daemon compliance tests.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from core.types import ProgramSettings, ProviderConfig, ProviderName
from providers.ollama_catalog import discover_models, get_daemon_info, show_model
from providers.ollama_provider import OllamaProvider
from providers.registry import get_capabilities


class TestEndpointSemantics:
    def test_default_endpoint(self) -> None:
        assert ProgramSettings().ollama_endpoint == "http://localhost:11434"
    def test_custom_endpoint(self) -> None:
        from core.types import settings_from_dict
        cfg = settings_from_dict({"ollama_endpoint": "http://192.168.1.100:11434"})
        assert cfg.ollama_endpoint == "http://192.168.1.100:11434"
    def test_round_trip(self) -> None:
        from core.types import settings_from_dict, settings_to_storable_dict
        cfg = settings_from_dict({"ollama_endpoint": "http://myhost:11434"})
        cfg2 = settings_from_dict(settings_to_storable_dict(cfg))
        assert cfg2.ollama_endpoint == "http://myhost:11434"
    def test_key_for_returns_endpoint(self) -> None:
        assert ProgramSettings().key_for(ProviderName.OLLAMA).get_secret() == "http://localhost:11434"
    def test_provider_uses_endpoint(self) -> None:
        assert OllamaProvider("http://myhost:9999")._endpoint == "http://myhost:9999"

class TestModelDiscovery:
    @patch("providers.ollama_catalog.httpx.get")
    def test_discover_parses(self, mock_get: MagicMock) -> None:
        r = MagicMock()
        r.raise_for_status = MagicMock()
        r.json.return_value = {"models": [{"name": "gemma3:2b", "size": 1500000000, "details": {"family": "gemma", "parameter_size": "2B"}}, {"name": "llama3:8b", "size": 4800000000, "details": {"family": "llama"}}]}
        mock_get.return_value = r
        models = discover_models("http://localhost:11434")
        assert len(models) == 2
        assert models[0].name == "gemma3:2b"
        assert models[0].family == "gemma"
    @patch("providers.ollama_catalog.httpx.get")
    def test_discover_empty(self, mock_get: MagicMock) -> None:
        r = MagicMock()
        r.raise_for_status = MagicMock()
        r.json.return_value = {"models": []}
        mock_get.return_value = r
        assert discover_models("http://localhost:11434") == []
    @patch("providers.ollama_catalog.httpx.get")
    def test_discover_connect_error(self, mock_get: MagicMock) -> None:
        import httpx
        mock_get.side_effect = httpx.ConnectError("refused")
        assert discover_models("http://localhost:11434") == []
    @patch("providers.ollama_catalog.httpx.get")
    def test_discover_timeout(self, mock_get: MagicMock) -> None:
        import httpx
        mock_get.side_effect = httpx.TimeoutException("timeout")
        assert discover_models("http://localhost:11434") == []

class TestCapabilityDiscovery:
    @patch("providers.ollama_catalog.httpx.post")
    def test_show_parses(self, mock_post: MagicMock) -> None:
        r = MagicMock()
        r.raise_for_status = MagicMock()
        r.json.return_value = {"details": {"family": "gemma"}, "template": "t", "system": "sys", "capabilities": ["completion"]}
        mock_post.return_value = r
        d = show_model("http://localhost:11434", "gemma3:2b")
        assert d.family == "gemma"
        assert d.supports_system is True
    @patch("providers.ollama_catalog.httpx.post")
    def test_show_error_fallback(self, mock_post: MagicMock) -> None:
        mock_post.side_effect = Exception("down")
        assert show_model("http://localhost:11434", "gemma3:2b").name == "gemma3:2b"

class TestDaemonInfo:
    @patch("providers.ollama_catalog.httpx.get")
    def test_reachable(self, mock_get: MagicMock) -> None:
        def se(url, **kw):
            r = MagicMock()
            r.raise_for_status = MagicMock()
            r.json.return_value = {"version": "0.6.2"} if "/api/version" in url else {"models": [{"name": "gemma3:2b"}]}
            return r
        mock_get.side_effect = se
        info = get_daemon_info("http://localhost:11434")
        assert info.reachable is True
        assert info.version == "0.6.2"
    @patch("providers.ollama_catalog.httpx.get")
    def test_unreachable(self, mock_get: MagicMock) -> None:
        import httpx
        mock_get.side_effect = httpx.ConnectError("refused")
        assert get_daemon_info("http://localhost:11434").reachable is False

class TestAdapterCompliance:
    @patch("providers.ollama_provider.httpx.post")
    def test_generate_uses_api_chat(self, mock_post: MagicMock) -> None:
        r = MagicMock()
        r.raise_for_status = MagicMock()
        r.json.return_value = {"message": {"content": "Hello"}, "eval_count": 5}
        mock_post.return_value = r
        text, _tokens = OllamaProvider("http://localhost:11434").generate(model="gemma3:2b", system_prompt="", transcript=[], objective="", max_output_tokens=100, context_turns=5, provider_config=ProviderConfig())
        assert text == "Hello"
        assert "/api/chat" in str(mock_post.call_args)

class TestNonRegression:
    def test_openai_caps(self) -> None:
        assert get_capabilities(ProviderName.OPENAI).supports_streaming is True
    def test_anthropic_caps(self) -> None:
        assert get_capabilities(ProviderName.ANTHROPIC).supports_streaming is True
    def test_ollama_local(self) -> None:
        assert get_capabilities(ProviderName.OLLAMA).local_execution is True

