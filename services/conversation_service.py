"""
services/conversation_service.py
──────────────────────────────────
Core conversation orchestration — fully decoupled from Tkinter.

v4.0.0a1 additions:
  - request_turn() accepts an optional OrchestratorConfig
  - TurnPolicy.CRITIQUE routes cell packs per provider role
  - _compile_for_turn() centralises system-prompt assembly with policy awareness
"""
from __future__ import annotations

import queue
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Final

from core.errors import PersistenceError, WorkbenchError
from core.logging_config import get_logger
from core.measurements import measured_tokens, valid_cost
from core.memory_cells import compile_system_prompt, get_cell_pack
from core.trace_context import trace_fields
from core.types import (
    ErrorMessage,
    PluginResult,
    ProgramSettings,
    ProviderName,
    ResultMessage,
    Role,
    Speaker,
    StoredMemoryCell,
    StreamChunkMessage,
    StreamDoneMessage,
    Turn,
    WorkerMessage,
    now_iso,
    speaker_for_provider,
)
from core.worker_delivery import WorkerDelivery, WorkerIdentity, text_hash
from persistence.sqlite_store import SqliteStore, TurnUsageReceipt
from plugins.registry import get_plugin
from providers.model_catalog import ModelCatalogService
from providers.registry import create_provider
from services.bridge_run import validate_paid_budget
from services.orchestrator import OrchestratorConfig, TurnPolicy
from services.provider_history import eligible_history

log = get_logger("conversation_service")

_MODEL_CATALOG = ModelCatalogService()

MAX_TRANSCRIPT_MEMORY: Final[int] = 2000
RESULT_QUEUE_MAXSIZE: Final[int] = 4096

# Packs automatically assigned per role in CRITIQUE policy
_CRITIQUE_PACK_CRITIC    = "bridge_critic"
_CRITIQUE_PACK_ARCHITECT = "bridge_architect"


def _resolve_cells_for_turn(
    cfg: ProgramSettings,
    provider: ProviderName,
    orch: OrchestratorConfig | None,
) -> list[str]:
    """
    Return the active cell_ids list to use for this provider turn.

    Policy logic:
      BRIDGE / SINGLE / None → use cfg.active_memory_cells as-is
      CRITIQUE → inject role pack based on provider position in starter/participants
    """
    if orch is None or orch.turn_policy != TurnPolicy.CRITIQUE:
        return list(cfg.active_memory_cells)

    # In CRITIQUE policy, the starter is the architect; the other is the critic.
    is_architect = provider == orch.starter_provider
    pack_id = _CRITIQUE_PACK_ARCHITECT if is_architect else _CRITIQUE_PACK_CRITIC
    pack = get_cell_pack(pack_id)
    if pack is None:
        log.warning("CRITIQUE pack %r not found — falling back to default cells", pack_id)
        return list(cfg.active_memory_cells)

    log.info(
        "CRITIQUE policy: provider=%s role=%s pack=%s",
        provider.value,
        "architect" if is_architect else "critic",
        pack_id,
    )
    return list(pack.cell_ids)


class ConversationService:
    def __init__(self, store: SqliteStore) -> None:
        self._store = store
        self._transcript: list[Turn] = []
        self._lock = threading.RLock()
        self._history_epoch = 0
        self._session_id: str | None = None
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._busy = False

    # ─────────────────────────── session ──────────────────────────────────

    def load_session(self, session_id: str) -> list[Turn]:
        # Dual-bound: DB-side LIMIT (load_turns subquery) returns the
        # newest MAX_TURNS_IN_MEMORY turns; Python-side slice below is
        # belt-and-suspenders (ATTICUS_MPO_KERNEL_STABILIZATION_SPRINT_v1).
        with self._lock:
            self._history_epoch, turns = self._store.load_history(session_id)
            self._transcript = turns[-MAX_TRANSCRIPT_MEMORY:]
            self._session_id = session_id
        log.info("Loaded session %s: %d turns  %s", session_id, len(turns), trace_fields())
        return list(self._transcript)

    def new_session(self, name: str, objective: str = "", parent_session_id: str | None = None) -> str:
        sid = self._store.new_session(name, objective, parent_session_id=parent_session_id)
        with self._lock:
            self._transcript = []
            self._history_epoch = 0
            self._session_id = sid
        log.info("New session created: %s parent=%s  %s", sid, parent_session_id, trace_fields())
        return sid

    def clear_transcript(self) -> None:
        with self._lock:
            sid = self._session_id
            if sid:
                self._store.clear_session_turns(sid)
                self._history_epoch = self._store.history_epoch(sid)
            self._transcript = []
        log.info("Transcript cleared for session %s  %s", sid, trace_fields())

    def _sync_history(self) -> None:
        """Reconcile a peer clear or a previously uncertain commit before using this view."""
        sid = self._session_id
        if sid and self._history_epoch != self._store.history_epoch(sid):
            epoch, turns = self._store.load_history(sid)
            self._transcript = turns[-MAX_TRANSCRIPT_MEMORY:]
            self._history_epoch = epoch

    def get_transcript(self) -> list[Turn]:
        with self._lock:
            self._sync_history()
            return list(self._transcript)

    @property
    def session_id(self) -> str | None:
        return self._session_id

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._busy

    # ─────────────────────────── stored memory cells ──────────────────────

    def save_memory_cell(self, cell: StoredMemoryCell) -> None:
        """Persist a StoredMemoryCell via the store."""
        self._store.save_memory_cell(cell)

    def get_memory_cells(self, session_id: str) -> list[StoredMemoryCell]:
        """Retrieve all StoredMemoryCells for a session."""
        return self._store.get_memory_cells(session_id)

    # ─────────────────────────── transcript ───────────────────────────────

    def add_user_turn(self, text: str) -> Turn:
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text=text)
        self._commit_turn(turn)
        return turn

    def add_system_turn(self, text: str, *, visibility: str = "user") -> Turn:
        """Add a system/command result turn to the transcript."""
        turn = Turn(speaker=Speaker.SYSTEM, role=Role.SYSTEM, text=text, visibility=visibility)
        self._commit_turn(turn)
        return turn

    def commit_legacy_worker_output(
        self, parent_id: str, run_id: str, lines: tuple[str, ...], *, internal: bool,
    ) -> bool:
        """Keep the local legacy format. Only the captured parent can receive the turn."""
        if internal:
            lines = tuple(line for line in lines if line.strip()
                          and not line.startswith(("[operator", "[error", "[stub]", "Completed ")))
        if not lines or not parent_id or not run_id:
            return False
        prefix = f"[worker:{run_id}]" if internal else f"[from worker:{run_id}]"
        turn = Turn(speaker=Speaker.SYSTEM, role=Role.SYSTEM, session_id=parent_id,
                    text="\n".join(f"{prefix} {line}" for line in lines),
                    visibility="internal" if internal else "user")
        with self._lock:
            self._store.append_turn(parent_id, turn, verify_legacy_worker=True)
            if self._session_id == parent_id:
                self._remember_turn(turn)
        return True

    def apply_transcript_mutation(
        self,
        summary_text: str,
        preserve_prefix_turns: int = 0,
        preserve_suffix_turns: int = 0,
        reason: str = "compression",
    ) -> bool:
        """Replace compressible turns with a single synthetic summary turn.

        Operates under ``self._lock``.  Returns True if a mutation was
        applied, False if the compressible range was empty or too small.

        The caller is responsible for marshalling any UI rerender to the
        main thread *after* this method returns — this method does NOT
        touch Tkinter.
        """
        with self._lock:
            self._sync_history()
            total = len(self._transcript)
            prefix = min(preserve_prefix_turns, total)
            suffix = min(preserve_suffix_turns, total - prefix)
            compressible_end = total - suffix
            if compressible_end <= prefix:
                log.info(
                    "Transcript mutation skipped: no compressible range "
                    "(total=%d, prefix=%d, suffix=%d, reason=%s)",
                    total, prefix, suffix, reason,
                )
                return False

            summary_turn = Turn(
                speaker=Speaker.SYSTEM,
                role=Role.SYSTEM,
                text=f"[{reason}] {summary_text}",
            )
            new_transcript = [
                *self._transcript[:prefix],
                summary_turn,
                *self._transcript[compressible_end:],
            ]
            replaced_count = compressible_end - prefix
            self._transcript = new_transcript
            log.info(
                "Transcript mutation applied: replaced %d turns with summary "
                "(reason=%s, new length=%d)",
                replaced_count,
                reason,
                len(new_transcript),
            )
        return True

    @contextmanager
    def hold_request(self) -> Iterator[str]:
        """Protect a selected history period without locking across a provider call."""
        with self._lock:
            sid = self._session_id
            if sid is None:
                raise PersistenceError("Select or create a session first.")
            self._store.hold_manual(sid)
        try:
            yield sid
        finally:
            self._store.release_manual(sid)

    @contextmanager
    def ordinary_usage(
        self, session_id: str, input_tokens: int, output_tokens: int, cost_usd: float,
    ) -> Iterator[None]:
        """Serialize a desktop append and its charge in service-to-store order."""
        with self._lock:
            if not session_id or session_id != self._session_id:
                raise PersistenceError("The selected session changed.")
            try:
                self._sync_history()
            except (sqlite3.Error, PersistenceError):
                self._store.hold_failed_manual(session_id, input_tokens, output_tokens, cost_usd)
                raise
            previous = sum(turn.token_count for turn in self._transcript)
            with self._store.manual_usage(session_id, input_tokens, output_tokens, cost_usd, previous):
                yield

    def commit_manual_response(
        self, session_id: str, provider: ProviderName, text: str,
        input_tokens: int, output_tokens: int, cost_usd: float,
    ) -> None:
        with self.ordinary_usage(session_id, input_tokens, output_tokens, cost_usd):
            if text.strip():
                self.finalize_stream_turn(provider, text, output_tokens)

    def commit_auto_draft(self, session_id: str, text: str) -> Turn:
        """Publish the draft only after it is durable in the selected session."""
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text=text, session_id=session_id)
        with self._lock:
            self._require_auto_session(session_id)
            self._store.append_turn(session_id, turn)
            self._remember_turn(turn)
        return turn

    def commit_auto_response(
        self, session_id: str, *, run_id: str, turn_number: int, provider: ProviderName,
        model_id: str, text: str, input_tokens: int | None, output_tokens: int | None,
        cost_usd: float | None, complete: bool,
    ) -> Turn | None:
        """Persist one completion, preserving unknown usage even for a partial response."""
        receipt = self._usage_receipt(run_id, turn_number, provider, model_id, input_tokens,
                                      output_tokens, cost_usd, complete)
        turn = Turn(
            speaker=speaker_for_provider(provider), role=Role.ASSISTANT, text=text,
            session_id=session_id, token_count=output_tokens or 0, cost_usd=cost_usd or 0.0,
        ) if text.strip() else None
        with self._lock:
            self._require_auto_session(session_id)
            self._store.append_auto_response(session_id, turn, receipt)
            if turn is not None:
                self._remember_turn(turn)
        return turn

    @staticmethod
    def _usage_receipt(
        run_id: str, turn_number: int, provider: ProviderName, model_id: str,
        input_tokens: int | None, output_tokens: int | None, cost_usd: float | None, complete: bool,
    ) -> TurnUsageReceipt:
        if not run_id.strip() or type(turn_number) is not int or turn_number < 1 or not model_id.strip():
            raise PersistenceError("Missing provider dispatch identity.")
        if any(n is not None and measured_tokens(n) is None for n in (input_tokens, output_tokens)):
            raise PersistenceError("Invalid provider token count.")
        if cost_usd is not None and not valid_cost(cost_usd):
            raise PersistenceError("Invalid provider cost estimate.")
        return TurnUsageReceipt(
            run_id, turn_number, provider.value, model_id, input_tokens, output_tokens, cost_usd, complete,
        )

    def owns_store(self, store: SqliteStore) -> bool:
        return self._store is store

    def record_worker_usage(
        self, parent_id: str, *, run_id: str, turn_number: int, provider: ProviderName,
        model_id: str, input_tokens: int | None, output_tokens: int | None,
        cost_usd: float | None, complete: bool,
        owner: WorkerIdentity | None = None, source: str | None = None,
    ) -> bool:
        receipt = self._usage_receipt(run_id, turn_number, provider, model_id, input_tokens,
                                      output_tokens, cost_usd, complete)
        return self._store.record_worker_usage(parent_id, receipt, owner=owner, source=source)

    def handoff_worker_output(
        self, parent_id: str, *, run_id: str, handoff_id: str, text: str, internal: bool,
        delivery: WorkerDelivery | None = None,
    ) -> bool:
        """Commit against the captured parent even when the operator is reading another session."""
        if not run_id.strip() or not handoff_id.strip() or not text.strip():
            raise PersistenceError("Worker handoff requires a run, a handoff identity and finalized text.")
        turn = Turn(speaker=Speaker.SYSTEM, role=Role.SYSTEM, text=text, session_id=parent_id,
                    visibility="internal" if internal else "user", worker_origin="private" if internal else text_hash(text))
        with self._lock:
            inserted = self._store.append_worker_handoff(parent_id, run_id, handoff_id, turn, delivery=delivery)
            if self._session_id == parent_id:
                if inserted:
                    self._remember_turn(turn)
                else:
                    # A previous connection may have committed before its caller
                    # saw confirmation. Reconcile from durable rows on replay.
                    self._transcript = self._store.load_turns(parent_id)[-MAX_TRANSCRIPT_MEMORY:]
        return inserted

    def _require_auto_session(self, session_id: str) -> None:
        if not session_id or session_id != self._session_id:
            raise PersistenceError("The selected Bridge Auto session changed.")
        self._sync_history()

    def _remember_turn(self, turn: Turn) -> None:
        self._transcript.append(turn)
        if len(self._transcript) > MAX_TRANSCRIPT_MEMORY:
            self._transcript = self._transcript[-MAX_TRANSCRIPT_MEMORY:]

    def _commit_turn(self, turn: Turn) -> None:
        with self._lock:
            self._sync_history()
            sid = self._session_id
            turn.session_id = sid
            self._remember_turn(turn)
        if sid:
            try:
                self._store.append_turn(sid, turn)
            except PersistenceError as exc:  # narrowed from broad Exception
                log.warning("Failed to persist turn: %s  %s", exc, trace_fields())

    # ─────────────────────────── routing ──────────────────────────────────

    def next_bridge_provider(
        self,
        starter: ProviderName,
        participants: list[ProviderName] | None = None,
    ) -> ProviderName:
        active = participants or [ProviderName.OPENAI, ProviderName.ANTHROPIC]
        if not active:
            return starter
        log.debug("next_bridge_provider: starter=%s participants=%d  %s", starter.value, len(active), trace_fields())
        with self._lock:
            self._sync_history()
            for turn in reversed(self._transcript):
                if turn.speaker in (Speaker.OPENAI, Speaker.ANTHROPIC, Speaker.GEMINI, Speaker.OLLAMA):
                    current = ProviderName(turn.speaker.value)
                    if current in active:
                        idx = active.index(current)
                        return active[(idx + 1) % len(active)]
        return starter if starter in active else active[0]

    # ─────────────────────────── turn dispatch ─────────────────────────────

    def request_turn(
        self,
        provider: ProviderName,
        cfg: ProgramSettings,
        result_queue: queue.Queue[WorkerMessage],
        orch: OrchestratorConfig | None = None,
        *,
        background_turn: bool = False,
        purpose: str = "normal",
    ) -> None:
        """
        Fire a provider turn in a daemon thread.

        orch (OrchestratorConfig) governs:
          - turn policy (BRIDGE / SINGLE / CRITIQUE)
          - stop phrase override
          - provider role assignment for CRITIQUE
        When orch is None, behaves identically to the previous default (bridge).

        background_turn: when True, stream chunks are suppressed so the
        Tkinter UI sees no intermediate output.  The final result/done
        message is still placed on the queue so the caller (engine bridge)
        receives the payload, but the bridge is responsible for skipping
        transcript commit.
        """
        with self._lock:
            if self._busy:
                log.warning("request_turn called while busy — ignored")
                return
            if result_queue.full():
                raise ValueError("Free a result queue slot before starting a turn.")
            sid = self._session_id
            if sid:
                self._store.hold_manual(sid)
            started = False
            try:
                self._sync_history()
                if cfg.max_spend_usd is not None and provider != ProviderName.OLLAMA and sid:
                    validate_paid_budget(self._store, sid, cfg.max_spend_usd)
                self._busy = True
                self._stop_event.clear()
                transcript_snapshot = list(eligible_history(self._transcript))
                self._worker = threading.Thread(
                    target=self._run_turn,
                    args=(provider, cfg, transcript_snapshot, result_queue, orch, background_turn, purpose, sid),
                    daemon=True,
                    name=f"provider-worker-{provider.value}",
                )
                self._worker.start()
                started = True
            finally:
                if not started:
                    self._busy = False
                    if sid:
                        self._store.release_manual(sid)
        log.info("Started provider worker for %s (policy=%s, background=%s, purpose=%s)  %s",
                 provider.value, orch.turn_policy.value if orch else "default",
                 background_turn, purpose, trace_fields())

    def stop(self) -> None:
        self._stop_event.set()
        log.info("Stop event set")

    def close(self) -> None:
        with self._lock:
            self.stop()
            worker = self._worker
        if worker and worker is not threading.current_thread() and worker.is_alive():
            worker.join(timeout=3.0)
            if worker.is_alive():
                log.warning("Worker thread did not exit within timeout")

    def _run_turn(
        self,
        provider: ProviderName,
        cfg: ProgramSettings,
        transcript: list[Turn],
        result_queue: queue.Queue[WorkerMessage],
        orch: OrchestratorConfig | None,
        background_turn: bool = False,
        purpose: str = "normal",
        dispatch_session: str | None = None,
    ) -> None:
        terminal: WorkerMessage | None = None
        try:
            model = cfg.model_for(provider)
            model_option = _MODEL_CATALOG.get_model_option(provider, model)
            client = create_provider(
                cfg.key_for(provider), model_option,
                ollama_timeout_seconds=cfg.ollama_timeout_seconds,
            )
            p_cfg = cfg.pcfg_for(provider)

            # Resolve cell list (policy-aware)
            cell_ids = _resolve_cells_for_turn(cfg, provider, orch)

            compiled_prompt = compile_system_prompt(
                provider=provider,
                base_system_prompt=cfg.system_prompt_for(provider),
                objective=cfg.objective,
                selected_cell_ids=cell_ids,
            )
            system_prompt = compiled_prompt.system_prompt
            log.debug("Compiled %d layers for %s (purpose=%s)", len(compiled_prompt.layers), provider.value, purpose)

            if cfg.stream:
                def on_token(chunk: str) -> None:
                    # Keep one space for the terminal on bounded queues.
                    if background_turn or terminal is not None:
                        return
                    if result_queue.maxsize > 0 and result_queue.qsize() >= result_queue.maxsize - 1:
                        return
                    result_queue.put_nowait(StreamChunkMessage(type="stream_chunk", chunk=chunk))

                def on_done(full_text: str, token_count: int) -> None:
                    nonlocal terminal
                    if terminal is not None:
                        raise ValueError("Duplicate stream completion.")
                    msg: StreamDoneMessage = StreamDoneMessage(
                        type="stream_done",
                        provider=provider,
                        text=full_text,
                        token_count=token_count,
                    )
                    in_tok = getattr(client, "_last_input_tokens", None)
                    if in_tok is not None:
                        msg["input_token_count"] = in_tok
                    terminal = msg

                client.generate_stream(
                    model=model,
                    system_prompt=system_prompt,
                    transcript=transcript,
                    objective=cfg.objective,
                    max_output_tokens=cfg.max_output_tokens,
                    context_turns=cfg.context_turns,
                    provider_config=p_cfg,
                    on_token=on_token,
                    on_done=on_done,
                    stop_event=self._stop_event,
                )
                if terminal is None:
                    terminal = ErrorMessage(type="error", provider=provider, error="Stream ended without completion.")
            else:
                text, tokens = client.generate(
                    model=model,
                    system_prompt=system_prompt,
                    transcript=transcript,
                    objective=cfg.objective,
                    max_output_tokens=cfg.max_output_tokens,
                    context_turns=cfg.context_turns,
                    provider_config=p_cfg,
                )
                msg: ResultMessage = ResultMessage(type="result", provider=provider, text=text, token_count=tokens)
                in_tok = getattr(client, "_last_input_tokens", None)
                if in_tok is not None:
                    msg["input_token_count"] = in_tok
                terminal = msg

        except WorkbenchError as exc:
            log.error("Provider error (%s): %s | detail: %s", provider.value, exc.message, exc.detail)
            terminal = ErrorMessage(type="error", provider=provider, error=exc.message)
        except Exception as exc:  # pragma: no cover
            log.exception("Unexpected error in provider worker")
            terminal = ErrorMessage(type="error", provider=provider, error=f"Unexpected error: {type(exc).__name__}")
        finally:
            with self._lock:
                if dispatch_session:
                    self._store.release_manual(dispatch_session)
                self._busy = False
        # Publication hands off ownership. A consumer may immediately start
        # the next turn, even before put_nowait returns. Never clean up after it.
        result_queue.put_nowait(terminal)

    # ─────────────────────────── plugins ──────────────────────────────────

    def run_plugins(
        self,
        plugin_names: Sequence[str],
        code_runner_enabled: bool,
    ) -> list[Turn]:
        log.debug("run_plugins: plugins=%s  %s", list(plugin_names), trace_fields())
        last_text = ""
        with self._lock:
            self._sync_history()
            snapshot = list(eligible_history(self._transcript))
        for turn in reversed(snapshot):
            if turn.speaker in (Speaker.OPENAI, Speaker.ANTHROPIC, Speaker.GEMINI, Speaker.OLLAMA):
                last_text = turn.text
                break

        result_turns: list[Turn] = []
        for name in plugin_names:
            try:
                plugin = get_plugin(name)
                result: PluginResult = plugin.run(
                    snapshot, last_text, code_runner_enabled=code_runner_enabled
                )
            except Exception as exc:  # pragma: no cover
                log.exception("Plugin %r raised unexpectedly", name)
                result = PluginResult(
                    plugin_name=name,
                    output=f"[{name}] Plugin raised: {type(exc).__name__}",
                    success=False,
                    error=str(exc)[:300],
                )

            turn = Turn(
                speaker=Speaker.PLUGIN,
                role=Role.TOOL_RESULT,
                text=result.output,
                plugin_name=result.plugin_name,
            )
            self._commit_turn(turn)
            result_turns.append(turn)
            log.info("Plugin %r ran: success=%s", name, result.success)

        return result_turns

    # ─────────────────────────── stream/result finalization ───────────────

    def finalize_stream_turn(
        self, provider: ProviderName, full_text: str, token_count: int
    ) -> Turn:
        turn = Turn(
            speaker=speaker_for_provider(provider),
            role=Role.ASSISTANT,
            text=full_text,
            created_at=now_iso(),
            token_count=token_count,
        )
        self._commit_turn(turn)
        return turn

    def commit_result_turn(
        self, provider: ProviderName, text: str, token_count: int
    ) -> Turn:
        turn = Turn(
            speaker=speaker_for_provider(provider),
            role=Role.ASSISTANT,
            text=text,
            token_count=token_count,
        )
        self._commit_turn(turn)
        return turn
