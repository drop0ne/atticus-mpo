"""Tests for providers/model_catalog.py — model discovery and caching."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from core.types import ProviderName
from providers.model_catalog import (
    CACHE_SCHEMA_VERSION,
    ModelCatalogService,
    ModelGeneration,
    ModelOption,
    ModelSource,
    _make_fallback_options,
    _read_cache,
    _write_cache,
    resolve_model_capabilities,
)


class TestFallbackCatalog:
    def test_fallback_options_exist_for_all_providers(self) -> None:
        for provider in ProviderName:
            if provider == ProviderName.OLLAMA:
                continue  # B4: Ollama starts empty, daemon is authoritative
            options = _make_fallback_options(provider)
            assert len(options) > 0, f"No fallback models for {provider.value}"

    def test_fallback_options_are_model_option_type(self) -> None:
        options = _make_fallback_options(ProviderName.OPENAI)
        for opt in options:
            assert isinstance(opt, ModelOption)
            assert opt.provider == ProviderName.OPENAI
            assert opt.source == ModelSource.FALLBACK
            assert opt.adapter_compatible is True

    def test_fallback_model_ids_are_nonempty_strings(self) -> None:
        for provider in ProviderName:
            if provider == ProviderName.OLLAMA:
                continue  # B4: Ollama starts empty, daemon is authoritative
            options = _make_fallback_options(provider)
            for opt in options:
                assert isinstance(opt.model_id, str)
                assert len(opt.model_id) > 0

    def test_openai_fallback_contains_gpt54(self) -> None:
        options = _make_fallback_options(ProviderName.OPENAI)
        ids = {o.model_id for o in options}
        assert "gpt-5.4" in ids

    def test_openai_gpt54_is_default(self) -> None:
        options = _make_fallback_options(ProviderName.OPENAI)
        assert options[0].model_id == "gpt-5.4"

    def test_anthropic_fallback_contains_sonnet(self) -> None:
        options = _make_fallback_options(ProviderName.ANTHROPIC)
        ids = {o.model_id for o in options}
        assert any("sonnet" in mid for mid in ids)

    def test_gemini_fallback_contains_flash(self) -> None:
        options = _make_fallback_options(ProviderName.GEMINI)
        ids = {o.model_id for o in options}
        assert any("flash" in mid for mid in ids)


class TestCacheIO:
    def test_write_and_read_roundtrip(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        models = ["gpt-4o", "gpt-4o-mini"]
        with patch("providers.model_catalog.CACHE_PATH", cache_path), \
             patch("providers.model_catalog.ATTICUS_DIR", tmp_path):
            _write_cache(ProviderName.OPENAI, models)
            result = _read_cache(ProviderName.OPENAI)

        assert result is not None
        assert result.source == ModelSource.CACHE
        assert len(result.models) == 2
        assert result.models[0].model_id == "gpt-4o"
        assert result.fetched_at is not None

    def test_read_cache_returns_none_when_missing(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "nonexistent.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path):
            result = _read_cache(ProviderName.OPENAI)
        assert result is None

    def test_read_cache_returns_none_for_invalid_json(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        cache_path.write_text("not json", encoding="utf-8")
        with patch("providers.model_catalog.CACHE_PATH", cache_path):
            result = _read_cache(ProviderName.OPENAI)
        assert result is None

    def test_read_cache_returns_none_for_wrong_schema_version(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        cache_path.write_text(json.dumps({"schema_version": 999}), encoding="utf-8")
        with patch("providers.model_catalog.CACHE_PATH", cache_path):
            result = _read_cache(ProviderName.OPENAI)
        assert result is None

    def test_write_merges_with_existing_cache(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path), \
             patch("providers.model_catalog.ATTICUS_DIR", tmp_path):
            _write_cache(ProviderName.OPENAI, ["gpt-4o"])
            _write_cache(ProviderName.ANTHROPIC, ["claude-sonnet-4-20250514"])

            oai = _read_cache(ProviderName.OPENAI)
            ant = _read_cache(ProviderName.ANTHROPIC)

        assert oai is not None
        assert ant is not None
        assert oai.models[0].model_id == "gpt-4o"
        assert ant.models[0].model_id == "claude-sonnet-4-20250514"

    def test_cache_schema_version_is_written(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path), \
             patch("providers.model_catalog.ATTICUS_DIR", tmp_path):
            _write_cache(ProviderName.OPENAI, ["gpt-4o"])

        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        assert raw["schema_version"] == CACHE_SCHEMA_VERSION


class TestModelCatalogService:
    def test_get_models_returns_fallback_without_key(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path):
            svc = ModelCatalogService()
            result = svc.get_models(ProviderName.OPENAI)
        assert result.source == ModelSource.FALLBACK
        assert len(result.models) > 0

    def test_get_models_returns_cache_if_present(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path), \
             patch("providers.model_catalog.ATTICUS_DIR", tmp_path):
            _write_cache(ProviderName.OPENAI, ["cached-model-1", "cached-model-2"])
            svc = ModelCatalogService()
            result = svc.get_models(ProviderName.OPENAI)

        assert result.source == ModelSource.CACHE
        assert len(result.models) == 2

    def test_get_fallback_models_always_returns_fallback(self) -> None:
        svc = ModelCatalogService()
        result = svc.get_fallback_models(ProviderName.ANTHROPIC)
        assert result.source == ModelSource.FALLBACK

    def test_get_models_with_key_and_failed_live_falls_to_cache(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path), \
             patch("providers.model_catalog.ATTICUS_DIR", tmp_path):
            _write_cache(ProviderName.OPENAI, ["cached-gpt"])
            svc = ModelCatalogService()
            # Live fetch will fail with a bad key, should fall back to cache
            with patch.object(svc, "_fetch_live", return_value=None):
                result = svc.get_models(ProviderName.OPENAI, api_key="bad-key", force_refresh=True)

        assert result.source == ModelSource.CACHE
        assert result.models[0].model_id == "cached-gpt"

    def test_get_models_no_cache_no_key_returns_fallback(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "nonexistent.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path):
            svc = ModelCatalogService()
            result = svc.get_models(ProviderName.GEMINI)

        assert result.source == ModelSource.FALLBACK


class TestModelOption:
    def test_model_option_frozen(self) -> None:
        opt = ModelOption(
            provider=ProviderName.OPENAI,
            model_id="gpt-4o",
            display_name="GPT-4o",
        )
        with pytest.raises(AttributeError):
            opt.model_id = "changed"  # type: ignore[misc]

    def test_catalog_result_models_are_tuple(self) -> None:
        svc = ModelCatalogService()
        result = svc.get_fallback_models(ProviderName.OPENAI)
        assert isinstance(result.models, tuple)


class TestAnthropicCatalog:
    """Tests for the structured Anthropic model catalog."""

    def test_anthropic_fallback_has_preferred_models(self) -> None:
        options = _make_fallback_options(ProviderName.ANTHROPIC)
        preferred = [m for m in options if m.generation == ModelGeneration.PREFERRED]
        preferred_ids = {m.model_id for m in preferred}
        assert "claude-sonnet-4-6" in preferred_ids
        assert "claude-opus-4-6" in preferred_ids
        assert "claude-haiku-4-5-20251001" in preferred_ids

    def test_anthropic_fallback_has_legacy_models(self) -> None:
        options = _make_fallback_options(ProviderName.ANTHROPIC)
        legacy = [m for m in options if m.generation == ModelGeneration.LEGACY]
        assert len(legacy) >= 1
        assert any(m.model_id == "claude-sonnet-4-20250514" for m in legacy)

    def test_anthropic_fallback_preferred_before_legacy(self) -> None:
        options = _make_fallback_options(ProviderName.ANTHROPIC)
        generations = [m.generation for m in options]
        # All preferred should come before all previous, which come before all legacy
        first_previous = next((i for i, g in enumerate(generations) if g == ModelGeneration.PREVIOUS), len(generations))
        first_legacy = next((i for i, g in enumerate(generations) if g == ModelGeneration.LEGACY), len(generations))
        last_preferred = max((i for i, g in enumerate(generations) if g == ModelGeneration.PREFERRED), default=-1)
        assert last_preferred < first_previous
        assert first_previous <= first_legacy

    def test_anthropic_display_names_are_human_readable(self) -> None:
        options = _make_fallback_options(ProviderName.ANTHROPIC)
        for m in options:
            assert m.display_name != m.model_id, f"{m.model_id} should have a human-readable display_name"
            assert "[" in m.display_name, f"{m.model_id} display_name should include a status marker"

    def test_anthropic_sonnet46_is_default(self) -> None:
        options = _make_fallback_options(ProviderName.ANTHROPIC)
        assert options[0].model_id == "claude-sonnet-4-6"

    def test_anthropic_capability_metadata_present(self) -> None:
        options = _make_fallback_options(ProviderName.ANTHROPIC)
        for m in options:
            assert m.context_window is not None and m.context_window > 0
            assert m.max_output_tokens is not None and m.max_output_tokens > 0

    def test_anthropic_thinking_support_on_preferred(self) -> None:
        options = _make_fallback_options(ProviderName.ANTHROPIC)
        sonnet46 = next(m for m in options if m.model_id == "claude-sonnet-4-6")
        opus46 = next(m for m in options if m.model_id == "claude-opus-4-6")
        assert sonnet46.thinking_support is True
        assert opus46.thinking_support is True

class TestOpenAICatalog:
    def test_openai_fallback_has_preferred_models(self) -> None:
        options = _make_fallback_options(ProviderName.OPENAI)
        preferred_ids = {m.model_id for m in options if m.generation == ModelGeneration.PREFERRED}
        assert "gpt-5.2" in preferred_ids
        assert "gpt-5-mini" in preferred_ids
        assert "gpt-5-nano" in preferred_ids

    def test_openai_fallback_has_legacy_models(self) -> None:
        options = _make_fallback_options(ProviderName.OPENAI)
        legacy_ids = {m.model_id for m in options if m.generation == ModelGeneration.LEGACY}
        assert "gpt-4o" in legacy_ids
        assert "gpt-4o-mini" in legacy_ids

    def test_openai_preferred_before_legacy(self) -> None:
        options = _make_fallback_options(ProviderName.OPENAI)
        generations = [m.generation for m in options]
        first_previous = next((i for i, g in enumerate(generations) if g == ModelGeneration.PREVIOUS), len(generations))
        first_legacy = next((i for i, g in enumerate(generations) if g == ModelGeneration.LEGACY), len(generations))
        last_preferred = max((i for i, g in enumerate(generations) if g == ModelGeneration.PREFERRED), default=-1)
        assert last_preferred < first_previous
        assert first_previous <= first_legacy

    def test_openai_display_names_are_human_readable(self) -> None:
        options = _make_fallback_options(ProviderName.OPENAI)
        for m in options:
            assert m.display_name != m.model_id
            assert "[" in m.display_name

    def test_openai_gpt54_is_default_catalog_tail(self) -> None:
        options = _make_fallback_options(ProviderName.OPENAI)
        assert options[0].model_id == "gpt-5.4"


class TestGeminiCatalog:
    def test_gemini_fallback_has_preferred_models(self) -> None:
        options = _make_fallback_options(ProviderName.GEMINI)
        preferred_ids = {m.model_id for m in options if m.generation == ModelGeneration.PREFERRED}
        assert "gemini-2.5-pro" in preferred_ids
        assert "gemini-2.5-flash" in preferred_ids
        assert "gemini-2.5-flash-lite" in preferred_ids

    def test_gemini_preferred_before_previous(self) -> None:
        options = _make_fallback_options(ProviderName.GEMINI)
        generations = [m.generation for m in options]
        first_previous = next((i for i, g in enumerate(generations) if g == ModelGeneration.PREVIOUS), len(generations))
        last_preferred = max((i for i, g in enumerate(generations) if g == ModelGeneration.PREFERRED), default=-1)
        assert last_preferred < first_previous

    def test_gemini_display_names_are_human_readable(self) -> None:
        options = _make_fallback_options(ProviderName.GEMINI)
        for m in options:
            assert m.display_name != m.model_id
            assert "[" in m.display_name




class TestCatalogEnrichment:
    def test_live_openai_catalog_is_enriched_when_known(self) -> None:
        svc = ModelCatalogService()
        with patch.object(svc, "_fetch_live", return_value=["gpt-5.2", "gpt-4.1"]):
            result = svc.get_models(ProviderName.OPENAI, api_key="test-key", force_refresh=True)
        assert result.source == ModelSource.LIVE
        assert result.models[0].display_name.startswith("GPT-5.2")
        assert result.models[0].generation == ModelGeneration.PREFERRED
        assert result.models[1].generation == ModelGeneration.PREVIOUS

    def test_cache_gemini_catalog_is_enriched_when_known(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path), \
             patch("providers.model_catalog.ATTICUS_DIR", tmp_path):
            _write_cache(ProviderName.GEMINI, ["gemini-2.5-pro", "gemini-2.0-flash"])
            result = _read_cache(ProviderName.GEMINI)
        assert result is not None
        assert result.models[0].display_name.startswith("Gemini 2.5 Pro")
        assert result.models[0].generation == ModelGeneration.PREFERRED
        assert result.models[1].generation == ModelGeneration.PREVIOUS


class TestCapabilityResolver:
    def test_openai_gpt52_requires_developer_and_disables_sampling(self) -> None:
        caps = resolve_model_capabilities(ProviderName.OPENAI, "gpt-5.2")
        assert caps["requires_developer_role"] is True
        assert caps["supports_sampling"] is False
        assert caps["thinking_support"] is True

    def test_anthropic_modern_models_require_mutual_exclusion(self) -> None:
        caps = resolve_model_capabilities(ProviderName.ANTHROPIC, "claude-sonnet-4-6")
        assert caps["requires_mutually_exclusive_samplers"] is True
        assert caps["thinking_support"] is True

    def test_anthropic_legacy_model_allows_dual_samplers(self) -> None:
        caps = resolve_model_capabilities(ProviderName.ANTHROPIC, "claude-2.1")
        assert caps["requires_mutually_exclusive_samplers"] is False

    def test_gemini_preview_sets_thinking_support(self) -> None:
        caps = resolve_model_capabilities(ProviderName.GEMINI, "gemini-2.5-pro-preview")
        assert caps["thinking_support"] is True


class TestGetModelOption:
    def test_get_model_option_resolves_known_openai_model(self) -> None:
        svc = ModelCatalogService()
        option = svc.get_model_option(ProviderName.OPENAI, "gpt-5.2")
        assert option.model_id == "gpt-5.2"
        assert option.requires_developer_role is True
        assert option.supports_sampling is False

    def test_get_model_option_returns_custom_with_capabilities(self) -> None:
        svc = ModelCatalogService()
        option = svc.get_model_option(ProviderName.ANTHROPIC, "claude-future-model")
        assert option.source == ModelSource.CUSTOM
        assert option.requires_mutually_exclusive_samplers is True


class TestOpenAICacheFiltering:
    def test_openai_cache_filters_non_chat_models(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path), \
             patch("providers.model_catalog.ATTICUS_DIR", tmp_path):
            _write_cache(
                ProviderName.OPENAI,
                [
                    {
                        "model_id": "gpt-5.2",
                        "object": "model",
                        "created": 1,
                        "owned_by": "openai",
                        "chat_compatible": True,
                    },
                    {
                        "model_id": "gpt-4o-mini-tts",
                        "object": "model",
                        "created": 2,
                        "owned_by": "openai",
                        "chat_compatible": False,
                    },
                ],
            )
            result = _read_cache(ProviderName.OPENAI)

        assert result is not None
        assert [model.model_id for model in result.models] == ["gpt-5.2"]

    def test_openai_cache_upgrade_preserves_metadata_fields(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        with patch("providers.model_catalog.CACHE_PATH", cache_path), \
             patch("providers.model_catalog.ATTICUS_DIR", tmp_path):
            _write_cache(
                ProviderName.OPENAI,
                [
                    {
                        "model_id": "gpt-5.2",
                        "object": "model",
                        "created": 1,
                        "owned_by": "openai",
                        "chat_compatible": True,
                    },
                ],
            )

        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        provider_data = raw["providers"][ProviderName.OPENAI.value]
        stored_model = provider_data["models"][0]
        assert raw["schema_version"] == CACHE_SCHEMA_VERSION
        assert stored_model["model_id"] == "gpt-5.2"
        assert stored_model["object"] == "model"
        assert stored_model["created"] == 1
        assert stored_model["owned_by"] == "openai"
        assert stored_model["chat_compatible"] is True

    def test_legacy_schema_one_cache_is_still_readable(self, tmp_path: Path) -> None:
        cache_path = tmp_path / "model_cache.json"
        cache_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "providers": {
                        ProviderName.OPENAI.value: {
                            "fetched_at": "2026-03-29T00:00:00+00:00",
                            "models": ["gpt-5.2", "gpt-4o-mini-tts"],
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
        with patch("providers.model_catalog.CACHE_PATH", cache_path):
            result = _read_cache(ProviderName.OPENAI)

        assert result is not None
        assert [model.model_id for model in result.models] == ["gpt-5.2"]

    def test_live_openai_fetch_filters_non_chat_models(self) -> None:
        svc = ModelCatalogService()
        with patch.object(
            svc,
            "_fetch_live",
            return_value=[
                {
                    "model_id": "gpt-5.2",
                    "object": "model",
                    "created": 1,
                    "owned_by": "openai",
                    "chat_compatible": True,
                },
                {
                    "model_id": "gpt-4o-mini-tts",
                    "object": "model",
                    "created": 2,
                    "owned_by": "openai",
                    "chat_compatible": False,
                },
            ],
        ):
            result = svc.get_models(ProviderName.OPENAI, api_key="test-key", force_refresh=True)

        assert result.source == ModelSource.LIVE
        assert [model.model_id for model in result.models] == ["gpt-5.2"]
