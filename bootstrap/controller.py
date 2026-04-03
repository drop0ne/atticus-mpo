"""
bootstrap/controller.py
───────────────────────
Bootstrap state machine and execution controller.

Owns startup sequencing, emits structured log events, tracks
readiness/failure state, and coordinates the console→GUI handoff.

Every step emits through the standard Python logger so bootstrap
events appear in the same live-log stream used by runtime.
"""
from __future__ import annotations

import logging
import sys
from enum import StrEnum

from bootstrap.console_renderer import ConsoleRenderer
from platform_support.windows_console import hide_console

log = logging.getLogger("bootstrap.controller")


class BootState(StrEnum):
    """Explicit bootstrap state machine states."""

    BOOT_START = "BOOT_START"
    PROVENANCE_CHECK_START = "PROVENANCE_CHECK_START"
    PROVENANCE_CHECK_PASS = "PROVENANCE_CHECK_PASS"
    CONFIG_LOAD_START = "CONFIG_LOAD_START"
    CONFIG_LOAD_PASS = "CONFIG_LOAD_PASS"
    DATABASE_OPEN_START = "DATABASE_OPEN_START"
    DATABASE_OPEN_PASS = "DATABASE_OPEN_PASS"
    SERVICE_INIT_START = "SERVICE_INIT_START"
    SERVICE_INIT_PASS = "SERVICE_INIT_PASS"
    PROVIDER_INIT_START = "PROVIDER_INIT_START"
    PROVIDER_INIT_PASS = "PROVIDER_INIT_PASS"
    UI_BUILD_START = "UI_BUILD_START"
    UI_BUILD_PASS = "UI_BUILD_PASS"
    READY_WAIT = "READY_WAIT"
    HANDOFF_START = "HANDOFF_START"
    HANDOFF_PASS = "HANDOFF_PASS"
    BOOT_FAILED = "BOOT_FAILED"


class BootstrapController:
    """Orchestrate the console-first bootstrap sequence.

    Usage::

        ctrl = BootstrapController()
        ctrl.step(BootState.BOOT_START, "Starting ATTICUS bootstrap")
        # ... perform startup work, calling ctrl.step() at each gate ...
        ctrl.wait_for_handoff()  # blocks until operator continues
    """

    def __init__(self, theme: str = "terminal_70s") -> None:
        self.renderer = ConsoleRenderer(theme=theme)
        self.failed = False

    def step(
        self,
        state: BootState,
        msg: str = "",
        *,
        fail: bool = False,
        exc: Exception | None = None,
    ) -> None:
        """Record a bootstrap step, emit a structured log, and render to console.

        Parameters
        ----------
        state:
            The ``BootState`` being entered.
        msg:
            Human-readable description of the step.
        fail:
            If ``True``, mark the bootstrap as failed and render
            the failure block.
        exc:
            Optional exception to attach to the failure log entry.
        """
        if self.failed:
            return

        # Determine status tag for the log line
        if fail:
            status_str = "FAIL"
        elif state == BootState.READY_WAIT:
            status_str = "WAIT"
        elif state.value.endswith("_PASS"):
            status_str = "PASS"
        else:
            status_str = "START"

        log_msg = f"Step: {state} - {msg}"

        if fail:
            log.error("BOOT.STEP_FAIL: %s", log_msg, exc_info=exc)
            self.renderer.render_failure(state, msg)
            self.failed = True
        else:
            log.info("BOOT.STEP_%s: %s", status_str, log_msg)
            self.renderer.render_step(state, msg)

    def wait_for_handoff(self) -> None:
        """Block until the operator continues, then execute the console→GUI handoff.

        On failure: displays the failure summary and exits.
        On success: waits for Enter, hides the console, and returns
        so the caller can deiconify the Tk root.
        """
        if self.failed:
            self.renderer.wait_on_failure()
            sys.exit(1)

        self.step(BootState.READY_WAIT, "Ready.")
        self.renderer.wait_for_user()

        self.step(BootState.HANDOFF_START, "Executing handoff to GUI...")
        hide_console()
        self.step(BootState.HANDOFF_PASS, "Console hidden, GUI active.")
