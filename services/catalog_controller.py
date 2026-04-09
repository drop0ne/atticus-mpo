"""
services/catalog_controller.py
───────────────────────────────
Concrete controller for provider model catalog state.

Responsibilities:
- Refresh provider catalogs generically
- Cache latest successful catalogs
- Expose current catalog entries by ProviderName
- Own provider-specific fetch policy selection
- Normalize catalog results for UI consumption

Sprint: B5 — Settings / State / Catalog Consolidation
"""
from __future__ import annotations

from dataclasses import dataclass

from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import ProviderName
from providers.model_catalog import (
    CatalogResult,
    ModelCatalogService,
    ModelOption,
    ModelSource,
)

log = get_logger("catalog_controller")


@dataclass(slots=True)
class ProviderCatalogState:
    """Per-provider catalog snapshot."""

    source: ModelSource = ModelSource.FALLBACK
    fetched_at: str | None = None
    models: tuple[ModelOption, ...] = ()
    refresh_in_progress: bool = False
    last_error: str | None = None


class CatalogController:
    """Concrete controller — no abstract base, no registry."""

    def __init__(self) -> None:
        self._service = ModelCatalogService()
        self._catalogs: dict[str, ProviderCatalogState] = {}

    # ── Read access ──────────────────────────────────────────────────

    def get_catalog(self, provider: ProviderName) -> ProviderCatalogState:
        """Get the current catalog state for a provider."""
        return self._catalogs.get(provider.value, ProviderCatalogState())

    def get_models(self, provider: ProviderName) -> tuple[ModelOption, ...]:
        """Get the current model list for a provider."""
        return self.get_catalog(provider).models

    def get_model_option(self, provider: ProviderName, model_id: str) -> ModelOption:
        """Resolve a single model option (from catalog or custom)."""
        return self._service.get_model_option(provider, model_id)

    # ── Refresh ──────────────────────────────────────────────────────

    def refresh(
        self,
        provider: ProviderName,
        api_key: str | None = None,
        force: bool = False,
    ) -> CatalogResult:
        """Refresh a provider's catalog. Updates internal state.

        For Ollama, api_key should be the endpoint URL.
        Returns the CatalogResult for the caller to apply to UI.
        """
        state = self._catalogs.get(provider.value, ProviderCatalogState())
        state.refresh_in_progress = True
        state.last_error = None
        self._catalogs[provider.value] = state

        try:
            result = self._service.get_models(
                provider, api_key=api_key, force_refresh=force,
            )
            self._catalogs[provider.value] = ProviderCatalogState(
                source=result.source,
                fetched_at=result.fetched_at,
                models=result.models,
                refresh_in_progress=False,
                last_error=None,
            )
            log.info(
                "Catalog refreshed for %s: %d models [%s]  %s",
                provider.value, len(result.models), result.source.value, trace_fields(),
            )
            return result
        except Exception as exc:  # DEBT-02: catalog discovery — refresh failure must not crash controller
            self._catalogs[provider.value] = ProviderCatalogState(
                source=state.source,
                fetched_at=state.fetched_at,
                models=state.models,
                refresh_in_progress=False,
                last_error=str(exc),
            )
            log.warning("Catalog refresh failed for %s: %s  %s", provider.value, exc, trace_fields())
            # Return whatever we had before (fallback behavior)
            return self._service.get_fallback_models(provider)

    def get_fallback_models(self, provider: ProviderName) -> CatalogResult:
        """Get the fallback catalog for a provider (no network)."""
        result = self._service.get_fallback_models(provider)
        # Initialize catalog state if not present
        if provider.value not in self._catalogs:
            self._catalogs[provider.value] = ProviderCatalogState(
                source=result.source,
                models=result.models,
            )
        return result

    def refresh_all(
        self,
        keys: dict[ProviderName, str],
        force: bool = True,
    ) -> dict[ProviderName, CatalogResult]:
        """Refresh catalogs for all providers. Returns results dict."""
        results: dict[ProviderName, CatalogResult] = {}
        for provider in ProviderName:
            key = keys.get(provider, "")
            if key:
                results[provider] = self.refresh(provider, api_key=key, force=force)
            else:
                results[provider] = self.get_fallback_models(provider)
        return results
