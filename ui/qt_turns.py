"""Bridge headless WorkerSessions to the Qt workbench's GUI thread."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from core.errors import PersistenceError
from core.events import (
    COMPLETED,
    ERROR_RAISED,
    OUTPUT_CHUNK,
    STATUS_CHANGED,
    TURN_COMPLETED,
    TURN_STARTED,
)
from core.memory_cells import get_registry
from core.session import SessionState, WorkerSession
from core.trace_context import bind_trace
from core.types import ProgramSettings, ProviderName, SessionInfo
from persistence.sqlite_store import SqliteStore
from services.bridge_run import plan_bridge_auto, validate_paid_budget
from services.command_dispatch import dispatch, is_command
from services.conversation_service import ConversationService
from services.cost_service import estimate_turn_cost
from services.manual_turn import build_turn_adapter, eligible_bridge_providers, manual_turn_mission
from services.orchestrator import TurnPolicy
from services.transcript_manager import TranscriptManager
from ui.qt_auto_run import AutoRun


def _can_still_report_usage(worker: WorkerSession) -> bool:
    # Snapshot *before* draining. A terminal transition can race with a poll,
    # but all measurements are enqueued before that transition.
    return worker.state in (
        SessionState.STARTING, SessionState.RUNNING, SessionState.INTERRUPT_REQUESTED,
        SessionState.PAUSED_FOR_OPERATOR, SessionState.RESUMING, SessionState.COMPLETING,
    )


class ManualTurns(QObject):
    changed = Signal()
    status = Signal(str)
    busy_changed = Signal(bool)

    def __init__(
        self, svc: ConversationService, transcript: TranscriptManager, store: SqliteStore,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._svc = svc
        self._transcript = transcript
        self._store = store
        self._worker: WorkerSession | None = None
        self._session_id: str | None = None
        self._provider: ProviderName | None = None
        self._auto: AutoRun | None = None
        self._dispatching = False
        self._outcome = ""
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._poll)

    @property
    def busy(self) -> bool:
        return self._worker is not None

    @property
    def auto_active(self) -> bool:
        return self._auto is not None

    def send(self, provider: ProviderName, config: ProgramSettings, text: str) -> None:
        self._dispatch(config, text, provider)

    def next_bridge_provider(self, config: ProgramSettings) -> ProviderName:
        participants = eligible_bridge_providers(config)
        if not participants:
            raise ValueError("Configure an enabled provider with a model and connection in Settings.")
        if config.starter_provider not in participants:
            raise ValueError("Select an eligible Bridge starter in Settings.")
        return self._svc.next_bridge_provider(config.starter_provider, participants)

    def bridge_step(self, config: ProgramSettings, text: str) -> None:
        if config.turn_policy == TurnPolicy.SINGLE:
            raise ValueError("Bridge Step requires the Bridge turn policy.")
        self._dispatch(config, text, None)

    def bridge_auto(self, config: ProgramSettings, text: str) -> None:
        if self.busy or self._dispatching:
            raise ValueError("Wait for the current request to finish.")
        self._dispatching = True
        try:
            self._start_auto(config, text.strip())
        finally:
            self._dispatching = False

    @contextmanager
    def _starting(self, sid: str) -> Iterator[None]:
        """Protect the selected spend period until startup fails or the run finishes."""
        self._store.hold_manual(sid)
        try:
            yield
        finally:
            if self._worker is None:
                self._store.release_manual(sid)

    def _start_auto(self, config: ProgramSettings, text: str) -> None:
        sid = self._svc.session_id
        if sid is None:
            raise ValueError("Select or create a session first.")
        info = self._store.get_session(sid)
        if info is None:
            raise ValueError("The selected session no longer exists.")
        if self._command(config, text, sid):
            return
        with self._starting(sid), bind_trace(session_id=sid, actor="operator"):
            seed = self._transcript.get_committed_typed_turns()
            plan = plan_bridge_auto(config, info, seed, text)
            limit = plan.max_spend_usd if any(p != ProviderName.OLLAMA for p in plan.participants) else None
            if limit is not None:
                validate_paid_budget(self._store, sid, limit)
            if text:
                seed = (*seed, self._svc.commit_auto_draft(sid, text))
            try:
                worker = plan.build_worker(seed)
                if limit is not None:
                    validate_paid_budget(self._store, sid, limit)
                worker.start()
            except (RuntimeError, ValueError) as exc:  # Worker configuration and thread startup.
                self.changed.emit()
                detail = " Draft already saved." if text else ""
                self.status.emit(f"Could not start Bridge Auto: {exc}.{detail}")
                return
            self._worker = worker
            self._session_id = sid
            self._auto = AutoRun(plan, worker, self._svc, self._transcript, self._store, self.status.emit)
        self.busy_changed.emit(True)
        self.changed.emit()
        self.status.emit(self._auto.progress(f"Starting with {plan.participants[0].value}."))
        self._timer.start()

    def _dispatch(self, config: ProgramSettings, text: str, provider: ProviderName | None) -> None:
        if self.busy or self._dispatching:
            raise ValueError("Wait for the current request to finish.")
        self._dispatching = True
        try:
            self._start_turn(config, text.strip(), provider)
        finally:
            self._dispatching = False

    def _start_turn(self, config: ProgramSettings, text: str, provider: ProviderName | None) -> None:
        sid = self._svc.session_id
        info = self._store.get_session(sid) if sid else None
        if info is None:
            raise ValueError("Select or create a session first.")
        if self._command(config, text, info.id):
            return

        with self._starting(info.id):
            if not text and (provider is not None or not self._transcript.get_committed_typed_turns()):
                raise ValueError("Enter a message to begin.")
            if provider is None:
                provider = self.next_bridge_provider(config)
            self._validate(provider, config, info)
            if text:
                self._svc.add_user_turn(text)
            try:
                with bind_trace(session_id=sid, actor="operator"):
                    seed = self._transcript.get_committed_typed_turns()
                    chunk, profile = manual_turn_mission(provider, config)
                    adapter = build_turn_adapter(provider, config, seed)
                    worker = WorkerSession(chunk, profile, executor=adapter, seed_turns=seed)
                    # A peer can settle while the draft and adapter are prepared.
                    if config.max_spend_usd is not None and provider != ProviderName.OLLAMA:
                        validate_paid_budget(self._store, info.id, config.max_spend_usd)
                    worker.start()
            except Exception as exc:  # DEBT-02: worker initialization and thread startup boundary
                self.changed.emit()
                self.status.emit(f"Could not start {provider.value}: {exc}")
                return
            self._session_id = info.id
            self._worker = worker
            self._provider = provider
        self._outcome = "Request finished without a response."
        if config.stream:
            self._transcript.begin_stream(provider)
        self.busy_changed.emit(True)
        self.changed.emit()
        self.status.emit(f"Waiting for {provider.value}…")
        self._timer.start()

    def _command(self, config: ProgramSettings, text: str, sid: str) -> bool:
        if not is_command(text):
            return False
        result = dispatch(
            text, config=config, cell_registry=get_registry(),
            transcript=self._transcript.get_committed_typed_turns(), session_id=sid,
        )
        self._svc.add_user_turn(text)
        self._svc.add_system_turn(f"[CMD] {result}")
        self.changed.emit()
        self.status.emit("Command completed locally.")
        return True

    def _validate(self, provider: ProviderName, config: ProgramSettings, session: SessionInfo) -> None:
        if provider.value not in config.enabled_providers:
            raise ValueError(f"Enable {provider.value} in Settings first.")
        if not config.key_for(provider).get_secret().strip():
            if provider == ProviderName.OLLAMA:
                raise ValueError("Set the Ollama endpoint in Settings first.")
            raise ValueError(f"Set the {provider.value} API key in Settings first.")
        model = config.model_for(provider)
        if not model.strip():
            raise ValueError(f"Select a {provider.value} model in Settings first.")
        if config.max_spend_usd is not None and provider != ProviderName.OLLAMA:
            validate_paid_budget(self._store, session.id, config.max_spend_usd)
            if estimate_turn_cost(provider.value, model, 1, 1) == 0.0:
                raise ValueError(f"Cannot check the spend limit: {model} has no pricing estimate.")

    @Slot()
    def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel_and_discard()
            self.status.emit("Stopping the provider request…")

    @Slot()
    def _poll(self) -> None:
        worker = self._worker
        if worker is None:
            return
        if self._session_id != self._svc.session_id:
            worker.cancel_and_discard()
            self._transcript.cancel_stream()
            if _can_still_report_usage(worker):
                return
            # Never project a stale reply into the newly selected session.
            try:
                for event in worker.drain_events():
                    if event.session_id != worker.session_id:
                        continue
                    if self._auto is not None and event.event_type in (TURN_STARTED, TURN_COMPLETED):
                        self._auto.consume(event)
                    elif event.event_type == TURN_COMPLETED:
                        self._commit_result(event.payload, usage_only=True)
            except (PersistenceError, sqlite3.Error, ValueError) as exc:
                self._finish(f"Session changed. Could not save the response: {exc}")
                return
            self._finish("Session changed during the request. Response discarded.")
            return

        if self._auto is not None:
            self._poll_auto(self._auto)
            return

        dirty = False
        try:
            for event in worker.drain_events():
                payload = event.payload
                if event.event_type == OUTPUT_CHUNK and payload.get("streaming"):
                    self._transcript.append_chunk(str(payload["text"]))
                    dirty = True
                elif event.event_type == TURN_COMPLETED:
                    self._commit_result(payload)
                    dirty = True
                elif event.event_type == COMPLETED:
                    self._finish(self._outcome)
                    return
                elif event.event_type == ERROR_RAISED:
                    self._finish(f"Provider error: {payload.get('error') or 'Unknown error'}")
                    return
                elif event.event_type == STATUS_CHANGED and payload.get("state") == SessionState.DISCARDED.value:
                    self._finish("Provider request stopped.")
                    return
        except (sqlite3.Error, PersistenceError) as exc:
            worker.cancel_and_discard()
            self._finish(f"Could not record the response or its usage: {exc}")
            return
        if dirty:
            self.changed.emit()

    def _poll_auto(self, run: AutoRun) -> None:
        dirty = False
        worker = run.worker
        try:
            for event in worker.drain_events():
                dirty |= run.consume(event)
            result = worker.get_result()
            if result is not None:
                # The worker may publish its terminal turn between the drain and
                # this read. All turn events precede publication of get_result().
                for event in worker.drain_events():
                    run.consume(event)
                reason = "; ".join(result.errors) or result.report or result.final_state
                self._finish(reason)
                return
        except (PersistenceError, sqlite3.Error, ValueError) as exc:
            worker.cancel_and_discard()
            self._finish(f"Bridge Auto stopped: {exc}")
            return
        if dirty:
            self.changed.emit()

    def _commit_result(self, payload: dict[str, object], *, usage_only: bool = False) -> None:
        provider, sid = self._provider, self._session_id
        if provider is None or sid is None:
            return
        # TURN_COMPLETED carries the definitive result even when the provider
        # ignored streaming or normalized text after its last delta.
        input_tokens = int(str(payload.get("input_tokens") or 0))
        output_tokens = int(str(payload.get("output_tokens") or 0))
        model = str(payload["model_id"])
        cost = estimate_turn_cost(provider.value, model, input_tokens, output_tokens)
        if usage_only:
            with self._store.manual_usage(sid, input_tokens, output_tokens, cost, None):
                pass
            return
        if payload.get("cancelled") or payload.get("error"):
            # The discarded terminal is accounting evidence only. Let _finish
            # retain the already displayed preview exactly once.
            self._svc.commit_manual_response(sid, provider, "", input_tokens, output_tokens, cost)
            return
        self._transcript.cancel_stream()
        text = str(payload["text"])
        self._svc.commit_manual_response(sid, provider, text, input_tokens, output_tokens, cost)
        if text.strip():
            self._outcome = "Response received."
        if payload.get("complete") is False:
            self._outcome = f"Incomplete response ({payload.get('finish_reason') or 'unknown reason'})."

    def _finish(self, message: str) -> None:
        self._timer.stop()
        try:
            if self._auto is not None:
                try:
                    message = self._auto.finish(message)
                except (PersistenceError, sqlite3.Error, ValueError) as exc:
                    message += f" Could not save the partial response: {exc}"
                self._auto = None
            elif self._transcript.is_streaming:
                if self._transcript.pending_text.strip():
                    self._transcript.finalize_stream(token_count=0)
                    message += " Partial response retained."
                else:
                    self._transcript.cancel_stream()
        finally:
            if self._session_id is not None:
                self._store.release_manual(self._session_id)
        self._worker = None
        self._session_id = None
        self._provider = None
        self.busy_changed.emit(False)
        self.changed.emit()
        self.status.emit(message)

    def close(self) -> None:
        if self._worker is not None:
            self._worker.cancel_and_discard()
            # A blocked provider may publish its measurement after Close.
            # Leave the timer and history guard intact until that terminal drain.
            pending = _can_still_report_usage(self._worker)
            self._poll()
            if self.busy and not pending:
                self._finish("Request stopped while closing.")
