"""
plugins/base.py
───────────────
Plugin interface for ATTICUS v5.x.

Sandbox Contract (DEBT-03, TDC-1 Phase 3):
A future sandbox implementation for CodeRunner must satisfy:
  1. Process isolation: subprocess runs in a separate process namespace
  2. Filesystem restriction: no access outside an ephemeral working directory
  3. Network isolation: no outbound network access unless explicitly permitted
  4. Memory/CPU limits: bounded resource consumption (cgroup or ulimit)
  5. Timeout enforcement: hard kill after configurable deadline (already implemented)
  6. Environment scrubbing: no API keys or secrets forwarded (already implemented)
  7. Output capping: bounded stdout/stderr (already implemented)

Until a sandbox satisfying all 7 requirements is implemented, CodeRunner
remains a developer convenience tool with explicit two-gate opt-in.
"""
from __future__ import annotations

import abc
from typing import Protocol, runtime_checkable

from core.types import PluginInfo, PluginResult, Turn


@runtime_checkable
class SandboxExecutor(Protocol):
    """Contract for a future code execution sandbox (DEBT-03).

    Any sandbox implementation must satisfy this protocol.  Until one
    is provided, CodeRunnerPlugin uses direct subprocess execution
    with two-gate opt-in and explicit runtime warnings.
    """

    def execute(
        self,
        code: str,
        *,
        timeout_seconds: int = 10,
        max_output_bytes: int = 32768,
    ) -> tuple[str, int]:
        """Execute code in an isolated sandbox.

        Returns:
            (output_text, return_code) — combined stdout/stderr, exit code.

        Must enforce: process isolation, filesystem restriction,
        network isolation, and resource limits.
        """
        ...


class BasePlugin(abc.ABC):
    """
    All plugins implement this interface.

    Contract:
    - run() must never raise — catch all exceptions and return PluginResult(success=False).
    - run() runs in the provider worker thread, not the UI thread.
    - Plugin output is appended to the transcript as a PLUGIN/TOOL_RESULT turn.
    """

    @classmethod
    @abc.abstractmethod
    def info(cls) -> PluginInfo:
        """Return static metadata about this plugin."""

    @abc.abstractmethod
    def run(
        self,
        transcript: list[Turn],
        last_text: str,
        sandbox_enabled: bool = False,  # deprecated alias
        code_runner_enabled: bool = False,
    ) -> PluginResult:
        """Execute the plugin. Must not raise."""
