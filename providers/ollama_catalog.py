"""
providers/ollama_catalog.py

Dynamic model discovery and capability querying for the Ollama daemon.

Sprint B3.1 — Ollama daemon compliance.

All network calls have short timeouts and try/except guards.
The UI must NEVER freeze if the daemon is unavailable.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)

_DISCOVERY_TIMEOUT = 3.0  # seconds — short to avoid UI freeze


@dataclass(frozen=True, slots=True)
class OllamaModelInfo:
    """Parsed model entry from GET /api/tags."""

    name: str
    size: int = 0
    digest: str = ""
    modified_at: str = ""
    family: str = ""
    parameter_size: str = ""
    quantization_level: str = ""

    @property
    def display_name(self) -> str:
        """Human-readable display name from the model tag."""
        return self.name


@dataclass(frozen=True, slots=True)
class OllamaModelDetail:
    """Parsed model details from POST /api/show."""

    name: str = ""
    family: str = ""
    parameter_size: str = ""
    quantization_level: str = ""
    template: str = ""
    system: str = ""
    supports_system: bool = True
    supports_tools: bool = False
    license: str = ""


@dataclass(frozen=True, slots=True)
class OllamaDaemonInfo:
    """Parsed daemon info from GET /api/version and GET /api/ps."""

    version: str = ""
    reachable: bool = False
    running_models: tuple[str, ...] = ()
    error: str | None = None


def discover_models(endpoint: str) -> list[OllamaModelInfo]:
    """Query GET /api/tags on the Ollama daemon.

    Returns a list of locally installed models.
    Returns an empty list if the daemon is unreachable.
    NEVER raises — all errors are caught and logged.
    """
    url = f"{endpoint.rstrip('/')}/api/tags"
    try:
        resp = httpx.get(url, timeout=_DISCOVERY_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except httpx.ConnectError:
        log.warning("Ollama daemon not reachable at %s", endpoint)
        return []
    except httpx.TimeoutException:
        log.warning("Ollama daemon timed out at %s", endpoint)
        return []
    except httpx.HTTPStatusError as exc:
        log.warning("Ollama daemon returned HTTP %d", exc.response.status_code)
        return []
    except Exception as exc:  # DEBT-02: Ollama catalog discovery — network/daemon errors must not crash catalog
        log.warning("Ollama discovery failed: %s", exc)
        return []

    models: list[OllamaModelInfo] = []
    for entry in data.get("models", []):
        details = entry.get("details", {})
        models.append(
            OllamaModelInfo(
                name=entry.get("name", ""),
                size=entry.get("size", 0),
                digest=entry.get("digest", ""),
                modified_at=entry.get("modified_at", ""),
                family=details.get("family", ""),
                parameter_size=details.get("parameter_size", ""),
                quantization_level=details.get("quantization_level", ""),
            )
        )
    log.info("Ollama discovery: %d models at %s", len(models), endpoint)
    return models


def show_model(endpoint: str, model_name: str) -> OllamaModelDetail:
    """Query POST /api/show for model capabilities.

    Returns a detail object. Returns defaults if the daemon is unreachable.
    NEVER raises.
    """
    url = f"{endpoint.rstrip('/')}/api/show"
    try:
        resp = httpx.post(
            url, json={"name": model_name}, timeout=_DISCOVERY_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:  # DEBT-02: Ollama catalog discovery — per-model detail fetch must not crash catalog
        log.warning("Ollama show_model(%s) failed: %s", model_name, exc)
        return OllamaModelDetail(name=model_name)

    details = data.get("details", {})
    template = data.get("template", "")
    system = data.get("system", "")
    caps = data.get("capabilities", [])

    return OllamaModelDetail(
        name=model_name,
        family=details.get("family", ""),
        parameter_size=details.get("parameter_size", ""),
        quantization_level=details.get("quantization_level", ""),
        template=template,
        system=system,
        supports_system=bool(system or "system" in template.lower()),
        supports_tools="tools" in caps if isinstance(caps, list) else False,
        license=data.get("license", ""),
    )


def get_daemon_info(endpoint: str) -> OllamaDaemonInfo:
    """Query GET /api/version and GET /api/ps for daemon diagnostics.

    NEVER raises. Returns a safe default if unreachable.
    """
    base = endpoint.rstrip("/")
    version = ""
    running: list[str] = []
    reachable = False

    try:
        resp = httpx.get(f"{base}/api/version", timeout=_DISCOVERY_TIMEOUT)
        resp.raise_for_status()
        version = resp.json().get("version", "")
        reachable = True
    except Exception as exc:  # DEBT-02: Ollama catalog discovery — daemon health check must not crash
        return OllamaDaemonInfo(
            reachable=False,
            error=f"Ollama daemon not reachable at {endpoint}: {exc}",
        )

    try:
        resp = httpx.get(f"{base}/api/ps", timeout=_DISCOVERY_TIMEOUT)
        resp.raise_for_status()
        for m in resp.json().get("models", []):
            running.append(m.get("name", ""))
    except Exception:  # DEBT-02: Ollama catalog discovery — ps endpoint is optional diagnostics
        pass

    return OllamaDaemonInfo(
        version=version,
        reachable=reachable,
        running_models=tuple(running),
    )
