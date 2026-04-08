"""
plugins/builtins/code_runner_plugin.py
───────────────────────────────────────
CodeRunnerPlugin — executes the first ```python block from the last turn
in a subprocess.

This is NOT a sandbox. The subprocess inherits the user's full environment,
filesystem, and network access. It is provided as a developer convenience
tool with explicit deny-by-default posture.

EXECUTION GATES (both must be satisfied to execute):
  1. ProgramSettings.code_runner_enabled must be True
     (set via the UI checkbox — explicit per-session consent)
  2. ATTICUS_ENABLE_CODE_RUNNER=1 (or legacy WORKBENCH_ENABLE_CODE_RUNNER=1)
     environment variable must be set
     (explicit operator-level opt-in at process start)

Rationale for two-gate design:
  The UI checkbox protects against accidental activation in a running session.
  The env var protects against a malicious config file enabling execution
  without operator knowledge. Both gates must be cleared independently.

Resource constraints applied:
  - Hard timeout: configurable, default 10 seconds (SIGKILL after)
  - Output cap: 32 KB combined stdout + stderr
  - Isolated interpreter flag (-I): ignores PYTHON* env vars & user site-packages
  - Scrubbed environment: only PATH + LANG forwarded (API keys stripped)
  - Ephemeral working directory: subprocess runs in a fresh TemporaryDirectory

NOT applied (out of scope for this project):
  - Network isolation
  - Filesystem restriction (chroot / namespaces)
  - Memory/CPU limits (requires cgroups or ulimit)

For true isolation, wrap the subprocess in bubblewrap (Linux), sandbox-exec
(macOS), or a Docker container and swap sys.executable for the container entry.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from core.logging_config import get_logger
from core.types import PluginInfo, PluginResult, Turn
from plugins.base import BasePlugin

log = get_logger("code_runner_plugin")

_TIMEOUT_S = 10
_MAX_OUTPUT_BYTES = 32 * 1024  # 32 KB
_ENV_GATE = "ATTICUS_ENABLE_CODE_RUNNER"
_LEGACY_ENV_GATE = "WORKBENCH_ENABLE_CODE_RUNNER"


def _env_gate_open() -> bool:
    """True only when ATTICUS_ENABLE_CODE_RUNNER=1 or the legacy alias is set."""
    return (
        os.environ.get(_ENV_GATE, "").strip() == "1"
        or os.environ.get(_LEGACY_ENV_GATE, "").strip() == "1"
    )


class CodeRunnerPlugin(BasePlugin):
    """
    Execute Python code blocks from model output.

    NOT a sandbox — requires explicit two-gate opt-in.
    See module docstring for full security posture.
    """

    @classmethod
    def info(cls) -> PluginInfo:
        return PluginInfo(
            name="code_runner",
            description=(
                f"⚠ UNSAFE — runs ```python blocks in a subprocess ({_TIMEOUT_S}s timeout). "
                f"Requires UI checkbox AND {_ENV_GATE}=1 env var (legacy {_LEGACY_ENV_GATE}=1 also accepted). Not isolated."
            ),
            requires_code_runner=True,
        )

    def run(
        self,
        transcript: list[Turn],
        last_text: str,
        sandbox_enabled: bool = False,  # kept for compat; prefer code_runner_enabled
        code_runner_enabled: bool = False,
    ) -> PluginResult:
        # Resolve: accept either flag name (migration compat)
        ui_gate = code_runner_enabled or sandbox_enabled

        if not ui_gate:
            return PluginResult(
                plugin_name="code_runner",
                output=(
                    "[CodeRunner] DISABLED — enable 'Code Runner' in settings "
                    "only when running trusted model output."
                ),
                success=False,
                error="ui_gate_closed",
            )

        if not _env_gate_open():
            return PluginResult(
                plugin_name="code_runner",
                output=(
                    f"[CodeRunner] DISABLED — environment gate not open. "
                    f"Set {_ENV_GATE}=1 before starting the application "
                    "to enable code execution (developer use only)."
                ),
                success=False,
                error="env_gate_closed",
            )

        match = re.search(r"```python\s*\n(.*?)```", last_text, re.DOTALL)
        if not match:
            return PluginResult(
                plugin_name="code_runner",
                output="[CodeRunner] No ```python block found in last turn.",
                success=False,
                error="no_code_block",
            )

        code = match.group(1)
        log.warning(
            "CodeRunner EXECUTING unsandboxed code (%d bytes). "
            "No network/filesystem/memory isolation is applied. "
            "This is a developer convenience tool, NOT a secure sandbox.",
            len(code),
        )
        tmp_dir: tempfile.TemporaryDirectory[str] | None = None
        try:
            tmp_dir = tempfile.TemporaryDirectory(prefix="atticus_cr_")
            script_path = Path(tmp_dir.name) / "script.py"
            script_path.write_text(code, encoding="utf-8")

            # Scrubbed environment: PATH + LANG only — strips all ATTICUS
            # secrets and host env.  Still NOT a sandbox (no network/fs isolation).
            scrubbed_env: dict[str, str] = {}
            path_val = os.environ.get("PATH", "")
            if path_val:
                scrubbed_env["PATH"] = path_val
            lang_val = os.environ.get("LANG", "")
            if lang_val:
                scrubbed_env["LANG"] = lang_val

            result = subprocess.run(
                [sys.executable, "-I", str(script_path)],
                capture_output=True,
                timeout=_TIMEOUT_S,
                cwd=tmp_dir.name,
                env=scrubbed_env,
            )
            stdout = result.stdout[:_MAX_OUTPUT_BYTES].decode("utf-8", errors="replace").strip()
            stderr = result.stderr[:_MAX_OUTPUT_BYTES].decode("utf-8", errors="replace").strip()

            if result.returncode == 0:
                body = stdout if stdout else "(no output)"
                return PluginResult(
                    plugin_name="code_runner",
                    output=f"[CodeRunner] EXIT 0\n{body}",
                    success=True,
                )
            body = f"STDOUT: {stdout}\nSTDERR: {stderr}" if (stdout or stderr) else "(no output)"
            return PluginResult(
                plugin_name="code_runner",
                output=f"[CodeRunner] EXIT {result.returncode}\n{body}",
                success=False,
                error=stderr[:300],
            )

        except subprocess.TimeoutExpired:
            return PluginResult(
                plugin_name="code_runner",
                output=f"[CodeRunner] Timeout after {_TIMEOUT_S}s.",
                success=False,
                error="timeout",
            )
        except OSError as exc:
            # Covers file-write and subprocess-launch failures
            return PluginResult(
                plugin_name="code_runner",
                output=f"[CodeRunner] OS error: {exc}",
                success=False,
                error=str(exc)[:300],
            )
        except Exception as exc:  # DEBT-02: CodeRunner runtime boundary
            # SDK/runtime boundary — must remain broad (DEBT-02 annotated)
            log.exception("Unexpected error in CodeRunnerPlugin.run")
            return PluginResult(
                plugin_name="code_runner",
                output=f"[CodeRunner] Unexpected error: {type(exc).__name__}",
                success=False,
                error=str(exc)[:300],
            )
        finally:
            if tmp_dir is not None:
                tmp_dir.cleanup()
