from __future__ import annotations

from core.types import PluginInfo, PluginResult, Turn
from plugins.base import BasePlugin


class EchoPlugin(BasePlugin):
    @classmethod
    def info(cls) -> PluginInfo:
        return PluginInfo(
            name="echo",
            description="Echoes the last turn's text (first 200 chars). Tests the plugin pipeline.",
        )

    def run(
        self,
        transcript: list[Turn],
        last_text: str,
        sandbox_enabled: bool = False,
        code_runner_enabled: bool = False,
    ) -> PluginResult:
        snippet = last_text[:200] + ("..." if len(last_text) > 200 else "")
        return PluginResult(plugin_name="echo", output=f"[Echo] {snippet}", success=True)
