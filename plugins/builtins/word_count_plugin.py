from __future__ import annotations

import re

from core.types import PluginInfo, PluginResult, Turn
from plugins.base import BasePlugin


class WordCountPlugin(BasePlugin):
    @classmethod
    def info(cls) -> PluginInfo:
        return PluginInfo(
            name="word_count",
            description="Reports word, character, and code-block counts for the last turn.",
        )

    def run(
        self,
        transcript: list[Turn],
        last_text: str,
        sandbox_enabled: bool = False,
        code_runner_enabled: bool = False,
    ) -> PluginResult:
        words = len(last_text.split())
        chars = len(last_text)
        code_blocks = len(re.findall(r"```", last_text)) // 2
        output = f"[WordCount] words={words}  chars={chars}  code_blocks≈{code_blocks}"
        return PluginResult(plugin_name="word_count", output=output, success=True)
