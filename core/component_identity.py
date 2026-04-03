"""
core/component_identity.py
───────────────────────────
Lightweight component identity conventions for ATTICUS v5.0.0-beta.2.

Provides stable string identifiers for major structural UI and headless
components.  These IDs are static and deterministic — they are NOT
dynamic UUIDs generated per widget event.

The identity registry is a simple dict mapping component_id → metadata.
Future work (deferred debug catalog database) can persist this registry
without changing the in-memory API.

Usage:
    from core.component_identity import register_component, get_component_registry

    register_component("main_window", category="ui", module="ui.app",
                       purpose="Primary application window")
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

from core.logging_config import get_logger

log = get_logger("component_identity")

_LOCK = threading.Lock()
_REGISTRY: dict[str, ComponentInfo] = {}


@dataclass(frozen=True, slots=True)
class ComponentInfo:
    """Metadata for a registered structural component."""

    component_id: str
    category: str         # "ui", "service", "core", "provider"
    module: str           # source module path
    purpose: str          # brief human-readable description
    symbol_name: str = "" # class or function name, if applicable


def register_component(
    component_id: str,
    *,
    category: str,
    module: str,
    purpose: str,
    symbol_name: str = "",
) -> ComponentInfo:
    """Register a major structural component with a stable identity.

    Idempotent: re-registering the same component_id overwrites.
    Thread-safe.
    """
    info = ComponentInfo(
        component_id=component_id,
        category=category,
        module=module,
        purpose=purpose,
        symbol_name=symbol_name,
    )
    with _LOCK:
        _REGISTRY[component_id] = info
    log.debug("Component registered: %s (%s/%s)", component_id, category, module)
    return info


def get_component(component_id: str) -> ComponentInfo | None:
    """Retrieve a registered component by ID."""
    with _LOCK:
        return _REGISTRY.get(component_id)


def get_component_registry() -> dict[str, ComponentInfo]:
    """Return a snapshot of all registered components."""
    with _LOCK:
        return dict(_REGISTRY)


def clear_registry() -> None:
    """Clear all registrations (for testing only)."""
    with _LOCK:
        _REGISTRY.clear()


# ── Built-in component registrations ────────────────────────────────────
#
# Core services and headless components register themselves here.
# UI components register at construction time (since they depend on Tkinter).
# This ensures the registry is populated even in headless/test environments.

def _register_builtins() -> None:
    """Register core headless components."""
    register_component("worker_registry", category="service",
                       module="services.worker_registry",
                       purpose="Thread-safe registry of active WorkerSession instances",
                       symbol_name="WorkerRegistry")
    register_component("worker_factory", category="service",
                       module="services.worker_factory",
                       purpose="Factory for spawning headless child workers",
                       symbol_name="WorkerFactory")
    register_component("cost_service", category="service",
                       module="services.cost_service",
                       purpose="Token and cost telemetry aggregation",
                       symbol_name="CostService")
    register_component("audit_service", category="service",
                       module="services.audit_service",
                       purpose="Durable SQLite audit trail",
                       symbol_name="AuditService")
    register_component("sampling_resolver", category="service",
                       module="services.sampling_resolver",
                       purpose="Symbolic-to-numeric sampling resolution with fail-closed matrix",
                       symbol_name="resolve_sampling")
    register_component("signal_parser", category="service",
                       module="services.signal_parser",
                       purpose="In-band XML spawn signal parser",
                       symbol_name="parse_spawn_signal")
    register_component("distillation_service", category="service",
                       module="services.distillation_service",
                       purpose="Child transcript distillation pipeline",
                       symbol_name="DistillationService")
    register_component("agent_coordinator", category="service",
                       module="services.agent_coordinator",
                       purpose="Parent/child lifecycle wiring",
                       symbol_name="AgentCoordinator")
    register_component("introspection_service", category="service",
                       module="services.introspection_service",
                       purpose="On-demand runtime snapshot",
                       symbol_name="capture_snapshot")
    register_component("launch_guard", category="core",
                       module="core.launch_guard",
                       purpose="Bootstrap validation and provenance capture",
                       symbol_name="validate_launch_context")
    register_component("session_turn_adapter", category="service",
                       module="services.session_turn_adapter",
                       purpose="Provider dispatch adapter with resolver wiring",
                       symbol_name="ProviderTurnAdapter")


_register_builtins()
