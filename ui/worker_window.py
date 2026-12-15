"""
ui/worker_window.py
───────────────────
Visual console for a headless WorkerSession.

v4.7.1 (D128): Worker UX & State Stabilization.
- Normalized transcript rendering (buffered turns, not raw chunks)
- Split control surface: Request Pause / Send / Send to Main Chat / Cancel & Discard
- Fixed cancel lifecycle (cancel → unregister → close)
- State audit logging on all lifecycle transitions
- Double-render prevention via streaming buffer consolidation

Layout:
  Row 0: Top bar — chunk title, session state, provider/model, elapsed time
  Row 1: Center — read-only ScrolledText transcript (formatted turns)
  Row 2: Bottom — instruction entry + Request Pause / Send / Send to Main / Cancel & Discard

Threading model:
  All widget writes happen on the Tk main thread via after() callbacks.
  The window never reads from or writes to the background thread directly.

Close policy:
  Active session → custom modal dialog (Cancel & Discard / Return)
  Terminal session → close normally
"""
from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from tkinter import scrolledtext, ttk

from core.events import (
    COMPLETED,
    ERROR_RAISED,
    INSTRUCTION_RECEIVED,
    OUTPUT_CHUNK,
    SESSION_STARTED,
    STATUS_CHANGED,
    SessionEvent,
)
from core.logging_config import get_logger
from core.profiles import MissionProfile
from core.results import MissionResult
from core.session import _TERMINAL_STATES, SessionState, WorkerSession
from core.work_chunk import WorkChunk

log = get_logger("ui.worker_window")

_POLL_MS = 100
_ELAPSED_MS = 1000

# Active states — session is doing work or waiting for operator
_ACTIVE_STATES = frozenset({
    SessionState.STARTING,
    SessionState.RUNNING,
    SessionState.INTERRUPT_REQUESTED,
    SessionState.PAUSED_FOR_OPERATOR,
    SessionState.RESUMING,
    SessionState.COMPLETING,
})

# States where "Send to Main Chat" is allowed (when content exists)
_EXPORT_ENABLED_STATES = frozenset({
    SessionState.CREATED,
    SessionState.PAUSED_FOR_OPERATOR,
    SessionState.COMPLETED,
})


def can_send_to_main_chat(state: SessionState, has_content: bool) -> bool:
    """Determine if Send to Main Chat should be enabled.

    Returns True only when exportable content exists AND the worker
    is in a safe export state (CREATED, PAUSED_FOR_OPERATOR, COMPLETED).
    """
    return has_content and (state in _EXPORT_ENABLED_STATES)


class WorkerWindow(tk.Toplevel):
    """Passive view + command dispatcher for a WorkerSession.

    Accepts an already-started WorkerSession.  Never contains execution
    logic, never imports providers, never writes to threads.
    """

    def __init__(
        self,
        parent: tk.Misc,
        session: WorkerSession,
        chunk: WorkChunk,
        profile: MissionProfile,
        on_complete: Callable[[str, MissionResult | None], None] | None = None,
        on_cancel: Callable[[str], None] | None = None,
        on_send_to_main: Callable[[str, str], None] | None = None,
        can_continue: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._chunk = chunk
        self._profile = profile
        self._on_complete = on_complete
        self._on_cancel = on_cancel
        self._on_send_to_main = on_send_to_main
        self._can_continue = can_continue
        self._completion_fired = False

        self._start_time = time.monotonic()
        self._poll_job: str | None = None
        self._elapsed_job: str | None = None

        # Part 2: Streaming buffer for turn consolidation
        self._stream_buffer: list[str] = []
        self._streaming_active = False
        # Track last completed assistant turn for "Send to Main Chat"
        self._last_assistant_turn: str = ""

        self.title(f"Worker — {chunk.title}")
        self.geometry("900x560")
        self.minsize(640, 400)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        self._build_top_bar()
        self._build_transcript()
        self._build_controls()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._start_polling()
        self._start_elapsed_timer()

        log.info(
            "WorkerWindow opened: session_id=%s chunk_id=%s",
            session.session_id, chunk.chunk_id,
        )

    # ── Top bar ───────────────────────────────────────────────────────

    def _build_top_bar(self) -> None:
        bar = ttk.Frame(self, padding=(8, 6))
        bar.grid(row=0, column=0, sticky="ew")
        bar.columnconfigure(1, weight=1)

        ttk.Label(bar, text=self._chunk.title, font=("", 11, "bold")).grid(
            row=0, column=0, sticky="w",
        )
        self._state_label = ttk.Label(
            bar, text=self._session.state.value, foreground="#555",
        )
        self._state_label.grid(row=0, column=1, sticky="w", padx=(12, 0))

        provider_text = f"{self._profile.provider} / {self._profile.model}"
        ttk.Label(bar, text=provider_text, foreground="#888").grid(
            row=0, column=2, sticky="e", padx=(6, 0),
        )
        self._elapsed_label = ttk.Label(bar, text="0:00", foreground="#888")
        self._elapsed_label.grid(row=0, column=3, sticky="e", padx=(12, 0))

    # ── Transcript ────────────────────────────────────────────────────

    def _build_transcript(self) -> None:
        self._transcript = scrolledtext.ScrolledText(
            self, wrap=tk.WORD, state=tk.DISABLED, font=("Consolas", 9),
        )
        self._transcript.grid(row=1, column=0, sticky="nsew", padx=8, pady=(4, 4))

        # Tag styles matching main transcript
        self._transcript.tag_configure("role_header", font=("Consolas", 9, "bold"))
        self._transcript.tag_configure("meta", foreground="#888888", font=("Consolas", 8))
        self._transcript.tag_configure("error", foreground="#c0392b", font=("Consolas", 9, "bold"))
        self._transcript.tag_configure("assistant", foreground="#066b4f")
        self._transcript.tag_configure("operator", foreground="#0b5cad")

    # ── Bottom controls ───────────────────────────────────────────────

    def _build_controls(self) -> None:
        frame = ttk.Frame(self, padding=(8, 4, 8, 8))
        frame.grid(row=2, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)

        # Instruction entry — multiline
        self._instruction_entry = tk.Text(
            frame, height=3, font=("Consolas", 9), wrap=tk.WORD,
        )
        self._instruction_entry.grid(
            row=0, column=0, sticky="ew", padx=(0, 6),
        )

        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=0, column=1, sticky="ne")

        self._interrupt_btn = ttk.Button(
            btn_frame, text="Request Pause", command=self._on_interrupt,
        )
        self._interrupt_btn.pack(fill=tk.X, pady=(0, 2))

        self._send_btn = ttk.Button(
            btn_frame, text="Send", command=self._on_send,
        )
        self._send_btn.pack(fill=tk.X, pady=(0, 2))

        self._send_main_btn = ttk.Button(
            btn_frame, text="Send to Main Chat", command=self._on_send_to_main_chat,
        )
        self._send_main_btn.pack(fill=tk.X, pady=(0, 2))

        self._cancel_btn = ttk.Button(
            btn_frame, text="Cancel & Discard", command=self._on_cancel_discard,
        )
        self._cancel_btn.pack(fill=tk.X)

    # ── Command dispatch ──────────────────────────────────────────────

    def _on_interrupt(self) -> None:
        log.info("Request Pause: session_id=%s", self._session.session_id)
        self._session.request_interrupt()

    def _on_send(self) -> None:
        """Send instruction to worker loop.

        State Constraint: If worker is RUNNING, must first trigger pause
        then enqueue instruction.  MUST NOT inject mid-stream.
        """
        text = self._instruction_entry.get("1.0", tk.END).strip()
        if not text or (self._can_continue is not None and not self._can_continue()):
            return

        state = self._session.state

        if state == SessionState.RUNNING:
            # Trigger pause first, then enqueue
            self._session.request_interrupt()
            log.info(
                "Send (auto-pause): session_id=%s text=%r",
                self._session.session_id, text[:80],
            )

        self._session.send_instruction(text)
        self._instruction_entry.delete("1.0", tk.END)
        log.info("Send: session_id=%s", self._session.session_id)

    def _on_send_to_main_chat(self) -> None:
        """Export worker output to main conversation.

        Payload Constraint:
        - If text is selected in transcript → export selection
        - Else → export last completed assistant turn only
        """
        if self._on_send_to_main is None:
            return

        # Check for text selection first
        try:
            selected = self._transcript.get(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            selected = ""

        if selected:
            if not selected.strip():
                return  # A blank selection never authorizes the rest of the response.
            payload = selected
        elif self._last_assistant_turn:
            payload = self._last_assistant_turn
        else:
            return  # nothing to export

        self._on_send_to_main(self._session.session_id, payload)
        log.info(
            "Send to Main Chat: session_id=%s len=%d",
            self._session.session_id, len(payload),
        )

    def _on_cancel_discard(self) -> None:
        """Cancel & Discard: cancel execution, do NOT merge, close window.

        Semantic Constraint:
        - MUST NOT merge transcript into parent
        - MUST discard session payload
        - MUST unregister worker from parent
        - MUST close the worker window
        """
        log.info("Cancel & Discard: session_id=%s", self._session.session_id)
        self._session.cancel_and_discard()

        # Fire on_cancel callback (parent unregisters without merge)
        if self._on_cancel is not None:
            self._on_cancel(self._session.session_id)

        self._cleanup_and_close()

    # ── Event polling ─────────────────────────────────────────────────

    def _start_polling(self) -> None:
        self._poll_events()

    def _poll_events(self) -> None:
        """Drain session events and update widgets on the Tk main thread."""
        if not self.winfo_exists():
            return

        events = self._session.drain_events()
        for event in events:
            self._handle_event(event)

        # Update button states based on current session state
        self._sync_button_states()

        # Fire on_complete callback exactly once when session reaches terminal
        if (
            not self._completion_fired
            and self._session.state in _TERMINAL_STATES
            and self._on_complete is not None
        ):
            self._completion_fired = True
            result = self._session.get_result()
            log.info(
                "WorkerWindow firing on_complete: session_id=%s state=%s",
                self._session.session_id, self._session.state.value,
            )
            self._on_complete(self._session.session_id, result)

        self._poll_job = self.after(_POLL_MS, self._poll_events)

    def _handle_event(self, event: SessionEvent) -> None:
        etype = event.event_type

        if etype == OUTPUT_CHUNK:
            text = str(event.payload.get("text", ""))
            is_streaming = bool(event.payload.get("streaming", False))
            is_final = bool(event.payload.get("final", False))

            if is_streaming:
                # Part 2: Buffer streaming chunks instead of raw rendering
                self._stream_buffer.append(text)
                if not self._streaming_active:
                    self._streaming_active = True
                    self._render_meta("[streaming…]")
                # Show progressive preview (replace streaming line)
                self._update_stream_preview("".join(self._stream_buffer))

            elif is_final and not self._streaming_active:
                # Non-streamed final output — render as formatted turn
                if text.strip():
                    self._finalize_turn(text.strip())

            elif not is_streaming and not is_final and text.strip():
                # Seed / meta output
                self._render_meta(text.strip())

        elif etype == STATUS_CHANGED:
            state_str = str(event.payload.get("state", ""))
            self._state_label.configure(text=state_str)
            if state_str in ("COMPLETED",):
                self._state_label.configure(foreground="#2a7d2a")
            elif state_str in ("FAILED", "DISCARDED", "CANCELLED"):
                self._state_label.configure(foreground="#c0392b")
            elif state_str in ("PAUSED_FOR_OPERATOR",):
                self._state_label.configure(foreground="#d4a017")
                # Finalize any active streaming buffer into a clean turn
                self._commit_stream_buffer()
            else:
                self._state_label.configure(foreground="#555")

            log.debug(
                "Worker state: session_id=%s → %s",
                self._session.session_id, state_str,
            )

        elif etype == SESSION_STARTED:
            self._render_meta("[session started]")

        elif etype == INSTRUCTION_RECEIVED:
            instruction = str(event.payload.get("instruction", ""))
            self._render_turn("OPERATOR", instruction, "operator")

        elif etype == COMPLETED:
            # Commit any remaining stream buffer
            self._commit_stream_buffer()
            report = str(event.payload.get("report", ""))
            self._render_meta(f"[completed] {report}")

        elif etype == ERROR_RAISED:
            self._commit_stream_buffer()
            error = str(event.payload.get("error", ""))
            self._render_turn("ERROR", error, "error")

    # ── Part 2: Normalized transcript rendering ───────────────────────

    def _render_turn(self, role: str, text: str, tag: str) -> None:
        """Render a formatted turn with role header."""
        self._transcript.configure(state=tk.NORMAL)
        self._transcript.insert(tk.END, f"\n[{role}]\n", "role_header")
        self._transcript.insert(tk.END, f"{text}\n", tag)
        self._transcript.configure(state=tk.DISABLED)
        self._transcript.see(tk.END)

    def _render_meta(self, text: str) -> None:
        """Render a meta/system line (session events, not conversation)."""
        self._transcript.configure(state=tk.NORMAL)
        self._transcript.insert(tk.END, f"{text}\n", "meta")
        self._transcript.configure(state=tk.DISABLED)
        self._transcript.see(tk.END)

    def _update_stream_preview(self, text: str) -> None:
        """Update the streaming preview area.

        Replaces content after the last [streaming…] marker to prevent
        accumulation of partial renders.
        """
        self._transcript.configure(state=tk.NORMAL)
        # Find the last streaming marker
        pos = self._transcript.search("[streaming…]", "1.0", tk.END, backwards=True)
        if pos:
            # Delete from after the marker line to end
            line_end = f"{pos} lineend + 1 char"
            self._transcript.delete(line_end, tk.END)
            self._transcript.insert(tk.END, f"{text}\n", "assistant")
        else:
            self._transcript.insert(tk.END, text, "assistant")
        self._transcript.configure(state=tk.DISABLED)
        self._transcript.see(tk.END)

    def _commit_stream_buffer(self) -> None:
        """Finalize the streaming buffer into a clean formatted turn.

        Prevents double rendering: replaces the streaming preview
        with a single canonical turn display.
        """
        if not self._stream_buffer:
            return

        full_text = "".join(self._stream_buffer).strip()
        self._stream_buffer.clear()
        self._streaming_active = False

        if not full_text:
            return

        # Track as last assistant turn for "Send to Main Chat"
        self._last_assistant_turn = full_text

        # Replace streaming preview with final formatted turn
        self._transcript.configure(state=tk.NORMAL)
        # Remove the streaming marker and preview
        pos = self._transcript.search("[streaming…]", "1.0", tk.END, backwards=True)
        if pos:
            self._transcript.delete(pos, tk.END)
        self._transcript.insert(
            tk.END,
            f"\n[{self._profile.provider.upper()}]\n",
            "role_header",
        )
        self._transcript.insert(tk.END, f"{full_text}\n", "assistant")
        self._transcript.configure(state=tk.DISABLED)
        self._transcript.see(tk.END)

    def _finalize_turn(self, text: str) -> None:
        """Render a non-streamed provider turn as a formatted turn."""
        self._last_assistant_turn = text
        self._render_turn(self._profile.provider.upper(), text, "assistant")

    def _sync_button_states(self) -> None:
        """Enable/disable buttons based on current session state."""
        state = self._session.state
        is_terminal = state in _TERMINAL_STATES
        is_paused = state == SessionState.PAUSED_FOR_OPERATOR
        is_running = state == SessionState.RUNNING

        # Request Pause: available when running
        self._interrupt_btn.configure(
            state=tk.NORMAL if is_running else tk.DISABLED,
        )
        # Send: available when paused OR running (auto-pauses if running)
        self._send_btn.configure(
            state=tk.NORMAL if (is_paused or is_running) else tk.DISABLED,
        )
        # Send to Main Chat: available only in specific states AND when content exists
        has_content = bool(self._last_assistant_turn)
        can_export = has_content and (state in _EXPORT_ENABLED_STATES)
        self._send_main_btn.configure(
            state=tk.NORMAL if can_export else tk.DISABLED,
        )
        # Cancel & Discard: available when not terminal
        self._cancel_btn.configure(
            state=tk.NORMAL if not is_terminal else tk.DISABLED,
        )

    # ── Elapsed time ──────────────────────────────────────────────────

    def _start_elapsed_timer(self) -> None:
        self._update_elapsed()

    def _update_elapsed(self) -> None:
        if not self.winfo_exists():
            return
        elapsed = int(time.monotonic() - self._start_time)
        minutes, seconds = divmod(elapsed, 60)
        self._elapsed_label.configure(text=f"{minutes}:{seconds:02d}")

        if self._session.state not in _TERMINAL_STATES:
            self._elapsed_job = self.after(_ELAPSED_MS, self._update_elapsed)

    # ── Close policy ──────────────────────────────────────────────────

    def _on_close(self) -> None:
        if self._session.state in _ACTIVE_STATES:
            self._show_close_confirm()
        else:
            self._cleanup_and_close()

    def _show_close_confirm(self) -> None:
        """Custom modal close-confirmation dialog for active sessions."""
        dialog = tk.Toplevel(self)
        dialog.title("Session Active")
        dialog.geometry("380x140")
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()

        dialog.update_idletasks()
        x = self.winfo_x() + (self.winfo_width() - 380) // 2
        y = self.winfo_y() + (self.winfo_height() - 140) // 2
        dialog.geometry(f"+{x}+{y}")

        result_var = tk.StringVar(value="return")

        ttk.Label(
            dialog,
            text="Session is active.\nCancel work or return to the window?",
            justify=tk.CENTER,
            padding=(16, 16, 16, 8),
        ).pack()

        btn_frame = ttk.Frame(dialog, padding=(16, 0, 16, 16))
        btn_frame.pack(fill=tk.X)

        def _cancel_discard() -> None:
            result_var.set("cancel")
            dialog.destroy()

        def _return() -> None:
            result_var.set("return")
            dialog.destroy()

        cancel_btn = ttk.Button(
            btn_frame, text="Cancel & Discard", command=_cancel_discard,
        )
        cancel_btn.pack(side=tk.LEFT, padx=(0, 6))

        ttk.Button(
            btn_frame, text="Return", command=_return,
        ).pack(side=tk.RIGHT)

        cancel_btn.focus_set()
        dialog.bind("<Escape>", lambda _: _return())
        dialog.protocol("WM_DELETE_WINDOW", _return)

        dialog.wait_window()

        if result_var.get() == "cancel":
            self._on_cancel_discard()

    def _cleanup_and_close(self) -> None:
        """Stop polling and close the window."""
        log.info("WorkerWindow closing: session_id=%s", self._session.session_id)
        if self._poll_job is not None:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        if self._elapsed_job is not None:
            self.after_cancel(self._elapsed_job)
            self._elapsed_job = None
        self.destroy()
