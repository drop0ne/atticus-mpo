"""
plugins/registry.py
────────────────────
Plugin registry for Dual LLM Workbench v3.2.

To add a plugin:
1. Subclass BasePlugin in plugins/builtins/.
2. Add to PLUGIN_REGISTRY below.
"""
from __future__ import annotations

from core.errors import PluginError
from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import PluginInfo
from plugins.base import BasePlugin
from plugins.builtins.code_runner_plugin import CodeRunnerPlugin
from plugins.builtins.echo_plugin import EchoPlugin
from plugins.builtins.word_count_plugin import WordCountPlugin

log = get_logger("plugin_registry")

PLUGIN_REGISTRY: dict[str, type[BasePlugin]] = {
    "echo":        EchoPlugin,
    "word_count":  WordCountPlugin,
    "code_runner": CodeRunnerPlugin,
}


def get_plugin(name: str) -> BasePlugin:
    log.debug("get_plugin: name=%s  %s", name, trace_fields())
    cls = PLUGIN_REGISTRY.get(name)
    if cls is None:
        raise PluginError(f"Unknown plugin: {name!r}. Known: {sorted(PLUGIN_REGISTRY)}")
    return cls()


def list_plugin_infos() -> list[PluginInfo]:
    return [cls.info() for cls in PLUGIN_REGISTRY.values()]
