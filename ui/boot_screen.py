"""
ui/boot_screen.py
──────────────────
DEPRECATED — Superseded by bootstrap/controller.py (console-first bootstrap).

This module is no longer instantiated in the startup path.  It remains in
tree temporarily for reference.  The console-first bootstrap migration replaced the Tk overlay approach with a native console
state machine + withdraw/deiconify handoff pattern.

Original purpose: IBM-green monochrome boot overlay for ATTICUS startup.
"""
from __future__ import annotations

import contextlib
import tkinter as tk
from typing import Final

from core.types import APP_VERSION, FRAMEWORK_VERSION

# ── Visual constants ─────────────────────────────────────────────────────────

_BG: Final[str] = "#0a0a0a"
_FG: Final[str] = "#33ff33"
_DIM: Final[str] = "#1a8a1a"
_BAR_BG: Final[str] = "#1a1a1a"
_FONT_TITLE: Final[tuple[str, int, str]] = ("Courier", 14, "bold")
_FONT_VERSION: Final[tuple[str, int]] = ("Courier", 11)
_FONT_FRAMEWORK: Final[tuple[str, int]] = ("Courier", 9)
_FONT_LOG: Final[tuple[str, int]] = ("Courier", 9)
_FONT_BAR: Final[tuple[str, int]] = ("Courier", 9)
_FONT_HINT: Final[tuple[str, int]] = ("Courier", 10)

_ASCII_TITLE: Final[str] = r"""
     █████╗ ████████╗████████╗██╗ ██████╗██╗   ██╗███████╗
    ██╔══██╗╚══██╔══╝╚══██╔══╝██║██╔════╝██║   ██║██╔════╝
    ███████║   ██║      ██║   ██║██║     ██║   ██║███████╗
    ██╔══██║   ██║      ██║   ██║██║     ██║   ██║╚════██║
    ██║  ██║   ██║      ██║   ██║╚██████╗╚██████╔╝███████║
    ╚═╝  ╚═╝   ╚═╝      ╚═╝   ╚═╝ ╚═════╝ ╚═════╝ ╚══════╝
""".strip("\n")


class BootScreen(tk.Frame):
    """IBM-green retro terminal boot overlay (in-window).

    Placed over the main window via place(relwidth=1, relheight=1).
    Blocks underlying UI with grab_set().  Dismisses on first click
    or keypress after startup signals readiness.

    Usage:
        boot = BootScreen(root, on_dismiss=callback)
        boot.place(relx=0, rely=0, relwidth=1, relheight=1)
        boot.set_status("Loading…", progress=0.3)
        boot.mark_ready()  # enables user dismissal
    """

    def __init__(
        self,
        parent: tk.Tk | tk.Frame,
        *,
        on_dismiss: object = None,
    ) -> None:
        super().__init__(parent, bg=_BG)
        self._on_dismiss = on_dismiss  # callback when user dismisses
        self._ready = False
        self._dismissed = False
        self._progress = 0.0
        self._log_lines: list[str] = []
        self._max_log_lines = 12

        self._build()

        # No event bindings or grabs here — mark_ready() handles everything
        # after startup completes.  This prevents spurious dismissal and
        # avoids focus/grab timing races with _deferred_startup().

    def mark_ready(self) -> None:
        """Signal that startup is complete; enable user dismissal.

        This is the ONLY place where event bindings and focus grabs are
        established.  Nothing happens in __init__ because _deferred_startup()
        blocks the event loop while building the UI, making early after()
        callbacks unreliable.

        Sequence: tkraise → grab_set → focus_force → bind events.
        This ensures the overlay is visually on top (above widgets created
        during _build_ui), captures all input, and responds to click/key.
        """
        self._ready = True
        self._hint_label.configure(text="Press any key or click to continue")
        # Ensure overlay is above all siblings created during _build_ui
        self.tkraise()
        # Capture all input — grab_set routes events to this widget
        with contextlib.suppress(tk.TclError):
            self.grab_set()
        # Force keyboard focus to this overlay
        self.focus_force()
        # Install dismiss bindings
        self.bind("<Button-1>", self._on_interact)
        self.bind("<Key>", self._on_interact)
        self.update_idletasks()  # ensure state is painted

    def _build(self) -> None:
        """Construct the two-half layout."""
        # ── Top half: ASCII title + version ──────────────────────
        top = tk.Frame(self, bg=_BG)
        top.pack(fill=tk.X, expand=False)

        # Vertical spacer
        tk.Frame(top, bg=_BG, height=40).pack()

        # ASCII title
        self._title_label = tk.Label(
            top, text=_ASCII_TITLE, font=_FONT_TITLE,
            fg=_FG, bg=_BG, justify=tk.CENTER,
        )
        self._title_label.pack()

        # App version
        tk.Label(
            top, text=APP_VERSION, font=_FONT_VERSION,
            fg=_FG, bg=_BG,
        ).pack(pady=(8, 0))

        # Framework version (smaller, dimmer)
        tk.Label(
            top, text=FRAMEWORK_VERSION, font=_FONT_FRAMEWORK,
            fg=_DIM, bg=_BG,
        ).pack(pady=(2, 0))

        # ── Bottom half: progress bar + boot log ─────────────────
        bottom = tk.Frame(self, bg=_BG)
        bottom.pack(fill=tk.BOTH, expand=True)

        # Separator line
        tk.Frame(bottom, bg=_DIM, height=1).pack(fill=tk.X, padx=30, pady=(16, 8))

        # Progress bar container
        bar_frame = tk.Frame(bottom, bg=_BAR_BG, height=18)
        bar_frame.pack(fill=tk.X, padx=30, pady=(0, 4))
        bar_frame.pack_propagate(False)

        self._bar_fill = tk.Frame(bar_frame, bg=_FG, width=0)
        self._bar_fill.place(x=0, y=0, relheight=1.0)

        self._bar_label = tk.Label(
            bar_frame, text="0%", font=_FONT_BAR,
            fg=_BG, bg=_FG, anchor=tk.CENTER,
        )
        self._bar_label.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        # Boot log (in-place streaming)
        self._log_text = tk.Text(
            bottom, font=_FONT_LOG, fg=_DIM, bg=_BG,
            height=self._max_log_lines, wrap=tk.WORD,
            bd=0, highlightthickness=0,
            insertbackground=_BG,  # hide cursor
            state=tk.DISABLED,
        )
        self._log_text.pack(fill=tk.BOTH, expand=True, padx=30, pady=(4, 4))

        # Ready hint (hidden until startup completes)
        self._hint_label = tk.Label(
            bottom, text="", font=_FONT_HINT,
            fg=_FG, bg=_BG,
        )
        self._hint_label.pack(pady=(0, 16))

    def set_status(self, message: str, *, progress: float | None = None) -> None:
        """Update boot log and optionally the progress bar."""
        self._log_lines.append(f"> {message}")
        if len(self._log_lines) > self._max_log_lines:
            self._log_lines = self._log_lines[-self._max_log_lines:]

        self._log_text.configure(state=tk.NORMAL)
        self._log_text.delete("1.0", tk.END)
        self._log_text.insert("1.0", "\n".join(self._log_lines))
        self._log_text.configure(state=tk.DISABLED)

        if progress is not None:
            self._progress = max(0.0, min(1.0, progress))
            # Use winfo_width for responsive sizing; fallback to 560
            container_w = self.winfo_width() if self.winfo_width() > 1 else 560
            bar_width = int(self._progress * max(100, container_w - 60))
            self._bar_fill.place(x=0, y=0, width=max(1, bar_width), relheight=1.0)
            pct = int(self._progress * 100)
            self._bar_label.configure(text=f"{pct}%")
            if self._progress > 0.5:
                self._bar_label.configure(fg=_BG, bg=_FG)
            else:
                self._bar_label.configure(fg=_FG, bg=_BAR_BG)

        self.update_idletasks()

    def _on_interact(self, event: tk.Event) -> str | None:
        """Dismiss the overlay on first click or keypress after ready."""
        if not self._ready or self._dismissed:
            return None
        self._dismissed = True
        self._dismiss()
        return "break"  # consume the event

    def _dismiss(self) -> None:
        """Tear down the overlay and notify the parent.

        CRITICAL: Do NOT call unbind_all() here.  The prior implementation
        used bind_all/unbind_all which stripped event bindings from every
        widget in the application, breaking transcript right-click menus,
        worker window interactions, and keyboard input globally.
        grab_release() + destroy() is sufficient for clean teardown.
        """
        with contextlib.suppress(tk.TclError):
            self.grab_release()
        callback = self._on_dismiss
        self.destroy()
        if callable(callback):
            callback()

    def close(self) -> None:
        """Force-close without waiting for user interaction."""
        if not self._dismissed:
            self._dismissed = True
            self._dismiss()
