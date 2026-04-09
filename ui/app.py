"""
ui/app.py
──────────
Main Tkinter operator console for ATTICUS.

UI responsibilities (only):
- Render transcript, status, session list
- Gather widget values into a ViewModel input object
- Delegate orchestration to ConversationService
- Drain result_queue on poll loop
- Own lifecycle: open store → open service → mainloop → close service → close store

Threading model:
- Main thread: Tkinter mainloop + queue polling
- Worker threads: spawned by ConversationService, communicate via bounded queue
- No mutable shared state between threads except the bounded queue
"""
from __future__ import annotations

import contextlib
import json
import logging
import queue
import threading
import tkinter as tk
import uuid as _uuid
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
from typing import Final, cast

# Console-first bootstrap (replaces Tk boot overlay)
from bootstrap.controller import BootState, BootstrapController
from core.env_diagnostics import get_env_report
from core.events import COMPLETED, ERROR_RAISED, OUTPUT_CHUNK, TURN_COMPLETED
from core.execution_plan import (
    StopReason,
)
from core.logging_config import (
    configure_logging,
    export_log_markdown,
    get_live_log_entries,
    get_log_file_path,
    get_logger,
    install_exception_bridges,
)
from core.memory_cells import (
    compile_system_prompt,
    get_cell_pack,
    get_registry,
    list_cell_packs,
    list_memory_cells,
)
from core.profiles import MissionProfile
from core.results import MissionResult
from core.session import _TERMINAL_STATES, WorkerSession
from core.trace_context import bind_trace
from core.types import (
    APP_VERSION,
    FRAMEWORK_VERSION,
    ErrorMessage,
    ProgramSettings,
    ProviderName,
    ResultMessage,
    SessionInfo,
    Speaker,
    StreamChunkMessage,
    StreamDoneMessage,
    Turn,
    WorkerMessage,
    settings_from_dict,
    settings_to_storable_dict,
)
from core.work_chunk import WorkChunk
from persistence.config_store import (
    InsecureStorageWarning,
    SecretStorageUnavailableError,
    key_storage_status,
)
from persistence.path_migration import ensure_atticus_dir
from persistence.sqlite_store import SqliteStore
from plugins.registry import list_plugin_infos
from providers.model_catalog import CatalogResult, ModelCatalogService, ModelOption
from services.command_dispatch import dispatch as dispatch_command
from services.command_dispatch import is_command
from services.conversation_service import RESULT_QUEUE_MAXSIZE, ConversationService
from services.cost_service import CostService
from services.engine_bridge import resolve_prompt_config_for_request
from services.formatting import format_turn_header
from services.loop_engine import LoopEngine, TurnMetrics
from services.orchestrator import TURN_POLICY_DESCRIPTIONS, TurnPolicy
from services.session_turn_adapter import ProviderTurnAdapter
from services.transcript_export import TranscriptExportService
from services.transcript_manager import TranscriptManager
from services.tts_service import (
    DummyTTSBackend,
    OpenAITTSBackend,
    TTSEvent,
    TTSService,
    TTSSpendEstimate,
)
from services.viewmodel import ViewConfigInput, WorkbenchViewModel
from ui.settings_dialog import SettingsDialog
from ui.worker_window import WorkerWindow

log = get_logger("ui.app")

APP_DIR: Final[Path] = Path.home() / ".atticus"
DB_PATH: Final[Path] = APP_DIR / "transcripts.db"

_POLL_MS: Final[int] = 100

_SAVE_DEBOUNCE_MS: Final[int] = 800  # R1B: debounce window for config saves


# ── B4.1: Centralized provider color map (Step 3) ──────────────────────────
# Single source of truth for provider-specific accent colors.
# Used by tab styling, headers, and status indicators.

PROVIDER_COLORS: Final[dict[str, dict[str, str]]] = {
    ProviderName.OPENAI.value:    {"active_bg": "#2E7D32", "active_fg": "#FFFFFF"},  # green
    ProviderName.ANTHROPIC.value: {"active_bg": "#8D6E35", "active_fg": "#FFFFFF"},  # warm amber
    ProviderName.GEMINI.value:    {"active_bg": "#4A148C", "active_fg": "#FFFFFF"},  # indigo
    ProviderName.OLLAMA.value:    {"active_bg": "#E65100", "active_fg": "#FFFFFF"},  # orange
}

DEFAULT_TAB_COLORS: Final[dict[str, str]] = {
    "active_bg": "#014F86",   # Coastal Blues dark accent
    "active_fg": "#FFFFFF",
}


# ── Run-state controller (R2C, D126) ─────────────────────────────────────


class AppRunState(StrEnum):
    """Centralized run states for the parent control plane."""

    IDLE = "idle"
    WORKER_RUNNING = "worker_running"      # WorkerSession owns execution
    BRIDGE_RUNNING = "bridge_running"      # WorkerSession autonomous rotation (D131)
    LEGACY_RUNNING = "legacy_running"      # Legacy: ConversationService owns execution
    CANCELLING = "cancelling"


# ── Worker registry entry (R2D, D126) ─────────────────────────────────────


@dataclass(slots=True)
class _WorkerEntry:
    """Registry entry for a parent-managed worker session."""

    session: WorkerSession
    window: WorkerWindow | None = None
    completed: bool = False


@dataclass(slots=True)
class TranscriptTurnRange:
    sequence: int
    speaker: Speaker
    tag_name: str
    speak_text: str


class DualLLMWorkbench(tk.Tk):

    def __init__(self, boot_ctrl: BootstrapController | None = None) -> None:
        super().__init__()
        self.withdraw()  # Goal 2: Hidden Tk startup — root invisible until handoff
        self._boot_ctrl = boot_ctrl

        ensure_atticus_dir()
        configure_logging()
        install_exception_bridges()
        log.info("Starting Atticus %s", APP_VERSION)

        self.title(f"Atticus {APP_VERSION} — Multi-Provider Orchestrator")
        self.geometry("1520x980")
        self.minsize(1200, 780)

        # ── Early init (fast, non-UI) ────────────────────────────────
        if self._boot_ctrl:
            self._boot_ctrl.step(BootState.DATABASE_OPEN_START, "Opening database...")
        try:
            self._store = SqliteStore(DB_PATH)
            self._store.open()
        except Exception as e:  # DEBT-02: SQLite SDK boundary — can raise OperationalError or filesystem errors
            if self._boot_ctrl:
                self._boot_ctrl.step(
                    BootState.DATABASE_OPEN_START,
                    f"unable to open sqlite store: {e}",
                    fail=True,
                    exc=e,
                )
                self._boot_ctrl.wait_for_handoff()
            raise
        if self._boot_ctrl:
            self._boot_ctrl.step(BootState.DATABASE_OPEN_PASS, "Database opened")

        self._svc = ConversationService(self._store)
        self._transcript_mgr = TranscriptManager(self._svc)
        self._result_queue: queue.Queue[WorkerMessage] = queue.Queue(maxsize=RESULT_QUEUE_MAXSIZE)
        self._loop_engine: LoopEngine | None = None
        self._transcript_export = TranscriptExportService()
        self._cost_service = CostService()
        self._last_turn_cost_usd = 0.0
        self._tts_service: TTSService | None = None
        self._transcript_turn_ranges: list[TranscriptTurnRange] = []
        self._last_run_mode: str | None = None
        self._log_window: tk.Toplevel | None = None
        # R2C: Centralized run state
        self._run_state = AppRunState.IDLE
        # R2D: Worker registry (replaces singular _worker_window)
        self._worker_registry: dict[str, _WorkerEntry] = {}
        self._active_session: WorkerSession | None = None  # headless session for manual sends
        self._session_poll_job: str | None = None
        # R1B: Debounced config save
        self._save_debounce_job: str | None = None
        self._log_text: scrolledtext.ScrolledText | None = None
        self._log_refresh_job: str | None = None
        # Live log filter state (D121)
        self._log_show_debug = tk.BooleanVar(value=False)
        self._log_show_info = tk.BooleanVar(value=True)
        self._log_show_warning = tk.BooleanVar(value=True)
        self._log_show_error = tk.BooleanVar(value=True)
        self._clipboard_text_cache: str | None = None
        self._session_fingerprint: tuple[tuple[str, str], ...] = ()

        self._shutdown_flag = False
        # Part 2 (D130): transcript noise filtering
        self._transcript_debug_mode = False

        if self._boot_ctrl:
            self._boot_ctrl.step(BootState.CONFIG_LOAD_START, "Loading provider configuration...")
        # B5: Controllers — concrete classes, no inheritance hierarchy
        from services.catalog_controller import CatalogController
        from services.settings_controller import SettingsController
        from services.state_controller import StateController
        self._settings_ctrl = SettingsController()
        self._state_ctrl = StateController()
        self._catalog_ctrl = CatalogController()
        self._cfg: ProgramSettings = self._settings_ctrl.load()
        self._vm = WorkbenchViewModel(config=self._cfg)
        self._catalog = ModelCatalogService()
        if self._boot_ctrl:
            self._boot_ctrl.step(BootState.CONFIG_LOAD_PASS, "Provider configuration loaded")

        # ── Run heavy startup synchronously (root is withdrawn) ──────
        self._deferred_startup()

    def _deferred_startup(self) -> None:
        """Complete heavy initialization.

        Called synchronously from __init__ while the root window is
        withdrawn.  The console bootstrap controller handles operator
        UX during this phase.
        """
        ctrl = self._boot_ctrl

        # TTS backend selection
        if ctrl:
            ctrl.step(BootState.SERVICE_INIT_START, "Initializing TTS pipeline...")
        try:
            oai_key = self._cfg.openai_key.get_secret()
            tts_backend: DummyTTSBackend | OpenAITTSBackend
            if oai_key:
                tts_backend = OpenAITTSBackend(api_key=oai_key)
                log.info("TTS: using OpenAI backend")
            else:
                tts_backend = DummyTTSBackend()
                log.info("TTS: no OpenAI key, using dummy backend")
            self._tts_service = TTSService(tts_backend)
            self._tts_service.set_callback(self._queue_tts_event)
            if ctrl:
                ctrl.step(BootState.SERVICE_INIT_PASS, "TTS initialized")
        except Exception as exc:  # TTS backend init — SDK boundary, can raise arbitrary errors
            log.warning("TTS service unavailable: %s", exc)
            # TTS is non-critical; log but do not fail bootstrap
            if ctrl:
                ctrl.step(BootState.SERVICE_INIT_PASS, f"TTS skipped: {exc}")

        if ctrl:
            ctrl.step(BootState.UI_BUILD_START, "Building operator console...")
        self._init_vars()
        self._install_sampling_guards()
        self._apply_coastal_theme()
        self._build_ui()
        self._apply_config(self._cfg)
        self._restore_cost_state()
        self._refresh_session_list()
        self._refresh_cost_dashboard()

        self.protocol("WM_DELETE_WINDOW", self._shutdown)
        self.after(_POLL_MS, self._process_queue)

        if ctrl:
            ctrl.step(BootState.UI_BUILD_PASS, "Console built successfully")
            ctrl.wait_for_handoff()

        self.deiconify()
        log.info("GUI handoff complete — main UI active")

    # ── Tkinter exception bridge (D121) ──────────────────────────────────

    def report_callback_exception(
        self,
        exc: type[BaseException],
        val: BaseException,
        tb: object,
    ) -> None:
        """Route Tkinter callback exceptions into the application logger."""
        log.exception("Tkinter callback exception", exc_info=(exc, val, tb))  # type: ignore[arg-type]

    def _shutdown(self) -> None:
        log.info("Shutdown initiated")
        self._shutdown_flag = True
        # R1B: Flush any pending debounced config save
        with contextlib.suppress(Exception):  # shutdown safety-net
            self._flush_pending_save()
        # Persist session cost state
        with contextlib.suppress(Exception):  # shutdown safety-net — must not prevent window close
            self._persist_session_usage()
        # Log window cleanup
        log_refresh_job = getattr(self, "_log_refresh_job", None)
        if log_refresh_job is not None:
            with contextlib.suppress(tk.TclError):  # Tkinter teardown — widget may already be gone
                self.after_cancel(log_refresh_job)
            self._log_refresh_job = None
        log_window = getattr(self, "_log_window", None)
        if log_window is not None and log_window.winfo_exists():
            with contextlib.suppress(tk.TclError):  # Tkinter teardown — widget may already be gone
                log_window.destroy()
            self._log_window = None
            self._log_text = None
        # TTS cleanup — stop playback and shut down worker thread
        if self._tts_service is not None:
            try:
                self._tts_service.stop()
                self._tts_service.shutdown()
            except Exception as exc:  # TTS backend teardown — can raise arbitrary SDK errors
                log.warning("TTS shutdown error: %s", exc)
        # Cancel active manual-send session
        if self._active_session is not None:
            with contextlib.suppress(Exception):  # shutdown safety-net — daemon thread may already be dead
                self._active_session.cancel_and_discard()
            self._active_session = None
        # Cancel all worker-registry sessions
        for _entry in list(self._worker_registry.values()):
            with contextlib.suppress(Exception):  # shutdown safety-net
                _entry.session.cancel_and_discard()
        self._worker_registry.clear()
        if self._loop_engine is not None:
            self._loop_engine.request_stop()
        self._svc.close()
        self._store.close()
        self.destroy()

    def _init_vars(self) -> None:
        self.openai_key_var = tk.StringVar()
        self.anthropic_key_var = tk.StringVar()
        self.openai_model_var = tk.StringVar()
        self.anthropic_model_var = tk.StringVar()
        self.gemini_key_var = tk.StringVar()
        self.gemini_model_var = tk.StringVar()
        self.openai_enabled_var = tk.BooleanVar(value=True)
        self.anthropic_enabled_var = tk.BooleanVar(value=True)
        self.gemini_enabled_var = tk.BooleanVar(value=True)
        self.objective_var = tk.StringVar()
        self.starter_var = tk.StringVar(value="openai")
        self.max_tokens_var = tk.IntVar(value=1200)
        self.context_turns_var = tk.IntVar(value=20)
        self.auto_turns_var = tk.IntVar(value=6)
        self.stop_phrase_var = tk.StringVar(value="[[STOP]]")
        self.stream_var = tk.BooleanVar(value=True)
        self.code_runner_var = tk.BooleanVar(value=False)
        self.active_pack_var = tk.StringVar(value="engineering_standard")
        self.turn_policy_var = tk.StringVar(value=TurnPolicy.BRIDGE.value)
        self.routing_mode_var = tk.StringVar(value="round_robin")
        self.fallback_provider_var = tk.StringVar(value="disabled")
        self.retry_failed_turn_once_var = tk.BooleanVar(value=False)
        self.max_spend_var = tk.StringVar(value="")  # blank = unlimited
        self.status_var = tk.StringVar(value="Idle")
        self.engine_state_var = tk.StringVar(value="idle")
        self.last_metrics_var = tk.StringVar(value="turn: —")
        self.cost_total_var = tk.StringVar(value="$0.0000")
        self.cost_last_turn_var = tk.StringVar(value="Last turn: $0.0000")
        self.cost_input_var = tk.StringVar(value="in: 0")
        self.cost_output_var = tk.StringVar(value="out: 0")
        self._base_prompt_openai: str = ""
        self._base_prompt_anthropic: str = ""
        self._base_prompt_gemini: str = ""
        self._engine_stream_turn: tuple[str, int] | None = None
        self._engine_stream_header_open = False
        self._committed_end_mark: str = "committed_end"
        self.openai_temp_var = tk.DoubleVar(value=0.2)
        self.anthropic_temp_var = tk.DoubleVar(value=0.2)
        self.gemini_temp_var = tk.DoubleVar(value=0.2)
        self.openai_topp_var = tk.DoubleVar(value=1.0)
        self.anthropic_topp_var = tk.DoubleVar(value=0.99)
        self.gemini_topp_var = tk.DoubleVar(value=0.95)
        self.openai_temp_enabled_var = tk.BooleanVar(value=True)
        self.anthropic_temp_enabled_var = tk.BooleanVar(value=True)
        self.gemini_temp_enabled_var = tk.BooleanVar(value=True)
        self.openai_topp_enabled_var = tk.BooleanVar(value=False)
        self.anthropic_topp_enabled_var = tk.BooleanVar(value=False)
        self.gemini_topp_enabled_var = tk.BooleanVar(value=False)

        # beta.1.2: Symbolic sampling controls (preferred over numeric vars)
        self.openai_heat_var = tk.StringVar(value="mid")
        self.anthropic_heat_var = tk.StringVar(value="mid")
        self.gemini_heat_var = tk.StringVar(value="mid")
        self.openai_topp_level_var = tk.StringVar(value="default_off")
        self.anthropic_topp_level_var = tk.StringVar(value="default_off")
        self.gemini_topp_level_var = tk.StringVar(value="default_off")

        # B2: Ollama local provider Tk variables
        self.ollama_endpoint_var = tk.StringVar(value="http://localhost:11434")
        self.ollama_model_var = tk.StringVar()
        self.ollama_temp_var = tk.DoubleVar(value=0.7)
        self.ollama_topp_var = tk.DoubleVar(value=0.95)
        self.ollama_temp_enabled_var = tk.BooleanVar(value=True)
        self.ollama_topp_enabled_var = tk.BooleanVar(value=False)
        self.ollama_heat_var = tk.StringVar(value="mid")
        self.ollama_topp_level_var = tk.StringVar(value="default_off")
        self.ollama_enabled_var = tk.BooleanVar(value=False)
        self._base_prompt_ollama: str = ""

        # Widget refs for settings-dialog panels.  Populated when the
        # SettingsDialog opens; cleared when it closes.  Helpers that touch
        # these must guard against empty dicts.
        self._model_combos: dict[str, ttk.Combobox] = {}
        self._model_source_labels: dict[str, ttk.Label] = {}
        self._model_display_map: dict[str, dict[str, str]] = {}
        self._model_id_to_display: dict[str, dict[str, str]] = {}
        self._sampling_scales: dict[tuple[ProviderName, str], ttk.Scale] = {}
        self._sampling_enable_checks: dict[tuple[ProviderName, str], ttk.Checkbutton] = {}
        self._sampling_combos: dict[tuple[ProviderName, str], ttk.Combobox] = {}
        self._sampler_trace_guard = False
        self._pack_names: list[str] = []
        self._pack_ids: list[str] = []
        self._policy_desc_var = tk.StringVar()

    def _apply_config(self, cfg: ProgramSettings) -> None:
        self._vm.apply_config(cfg)
        self.openai_key_var.set(cfg.openai_key.get_secret())
        self.anthropic_key_var.set(cfg.anthropic_key.get_secret())
        self.gemini_key_var.set(cfg.gemini_key.get_secret())
        self.openai_model_var.set(cfg.openai_model)
        self.anthropic_model_var.set(cfg.anthropic_model)
        self.gemini_model_var.set(cfg.gemini_model)
        self.ollama_endpoint_var.set(cfg.ollama_endpoint)
        self.ollama_model_var.set(cfg.ollama_model)
        self.objective_var.set(cfg.objective)
        # B4: Update control-plane goal display
        if hasattr(self, "_cp_goal_text"):
            self._cp_goal_text.config(state=tk.NORMAL)
            self._cp_goal_text.delete("1.0", tk.END)
            self._cp_goal_text.insert("1.0", cfg.objective)
            self._cp_goal_text.config(state=tk.DISABLED)
        self.starter_var.set(cfg.starter_provider.value)
        self.max_tokens_var.set(cfg.max_output_tokens)
        self.context_turns_var.set(cfg.context_turns)
        self.auto_turns_var.set(cfg.max_bridge_turns)
        self._vm.max_bridge_turns = cfg.max_bridge_turns
        self.stop_phrase_var.set(cfg.stop_phrase)
        self.turn_policy_var.set(cfg.turn_policy)
        self.routing_mode_var.set(cfg.routing_mode)
        self.fallback_provider_var.set(
            cfg.fallback_provider.value if cfg.fallback_provider is not None else "disabled"
        )
        self.retry_failed_turn_once_var.set(cfg.retry_failed_turn_once)
        self.max_spend_var.set(str(cfg.max_spend_usd) if cfg.max_spend_usd is not None else "")
        self.openai_enabled_var.set(ProviderName.OPENAI.value in cfg.enabled_providers)
        self.anthropic_enabled_var.set(ProviderName.ANTHROPIC.value in cfg.enabled_providers)
        self.gemini_enabled_var.set(ProviderName.GEMINI.value in cfg.enabled_providers)
        self.ollama_enabled_var.set(ProviderName.OLLAMA.value in cfg.enabled_providers)
        with contextlib.suppress(ValueError):
            self._vm.set_turn_policy(TurnPolicy(cfg.turn_policy))
        self.stream_var.set(cfg.stream)
        self.code_runner_var.set(cfg.code_runner_enabled)
        if cfg.active_pack_id:
            pack = get_cell_pack(cfg.active_pack_id)
            if pack:
                self.active_pack_var.set(pack.name)
        self._update_pack_label()
        self.openai_temp_var.set(cfg.openai_pcfg.temperature)
        self.anthropic_temp_var.set(cfg.anthropic_pcfg.temperature)
        self.gemini_temp_var.set(cfg.gemini_pcfg.temperature)
        self.ollama_temp_var.set(cfg.ollama_pcfg.temperature)
        self.openai_topp_var.set(cfg.openai_pcfg.top_p)
        self.anthropic_topp_var.set(cfg.anthropic_pcfg.top_p)
        self.gemini_topp_var.set(cfg.gemini_pcfg.top_p)
        self.ollama_topp_var.set(cfg.ollama_pcfg.top_p)
        self.openai_temp_enabled_var.set(cfg.openai_pcfg.temperature_enabled)
        self.anthropic_temp_enabled_var.set(cfg.anthropic_pcfg.temperature_enabled)
        # beta.1.2: Load symbolic sampling controls
        self.openai_heat_var.set(cfg.openai_pcfg.heat_level)
        self.anthropic_heat_var.set(cfg.anthropic_pcfg.heat_level)
        self.gemini_heat_var.set(cfg.gemini_pcfg.heat_level)
        self.ollama_heat_var.set(cfg.ollama_pcfg.heat_level)
        self.openai_topp_level_var.set(cfg.openai_pcfg.top_p_level)
        self.anthropic_topp_level_var.set(cfg.anthropic_pcfg.top_p_level)
        self.gemini_topp_level_var.set(cfg.gemini_pcfg.top_p_level)
        self.ollama_topp_level_var.set(cfg.ollama_pcfg.top_p_level)
        self.gemini_temp_enabled_var.set(cfg.gemini_pcfg.temperature_enabled)
        self.ollama_temp_enabled_var.set(cfg.ollama_pcfg.temperature_enabled)
        self.openai_topp_enabled_var.set(cfg.openai_pcfg.top_p_enabled)
        self.anthropic_topp_enabled_var.set(cfg.anthropic_pcfg.top_p_enabled)
        self.gemini_topp_enabled_var.set(cfg.gemini_pcfg.top_p_enabled)
        self.ollama_topp_enabled_var.set(cfg.ollama_pcfg.top_p_enabled)
        self._base_prompt_openai = cfg.openai_system_prompt
        self._base_prompt_anthropic = cfg.anthropic_system_prompt
        self._base_prompt_gemini = cfg.gemini_system_prompt
        self._base_prompt_ollama = cfg.ollama_system_prompt
        self._sync_policy_description()
        self._sync_policy_controls()
        self._sync_provider_buttons()
        self._set_status(self._vm.status)
        self._update_token_label()
        for provider in ProviderName:
            _p = provider
            def _init_caps_apply(_p: ProviderName = _p) -> None:
                self._refresh_model_capability_state(_p)
            self.after_idle(_init_caps_apply)

    def _read_view_input(self) -> ViewConfigInput:
        active_plugins = [name for name, var in self.plugin_vars.items() if var.get()]
        return ViewConfigInput(
            openai_key=self.openai_key_var.get(),
            anthropic_key=self.anthropic_key_var.get(),
            gemini_key=self.gemini_key_var.get(),
            openai_model=self.openai_model_var.get(),
            anthropic_model=self.anthropic_model_var.get(),
            gemini_model=self.gemini_model_var.get(),
            objective=self.objective_var.get(),
            openai_system_prompt=self._base_prompt_openai,
            anthropic_system_prompt=self._base_prompt_anthropic,
            gemini_system_prompt=self._base_prompt_gemini,
            ollama_model=self.ollama_model_var.get(),
            ollama_system_prompt=self._base_prompt_ollama,
            ollama_endpoint=self.ollama_endpoint_var.get(),
            starter_provider=self.starter_var.get(),
            max_output_tokens=int(self.max_tokens_var.get() or 1200),
            context_turns=int(self.context_turns_var.get() or 20),
            auto_turns=int(self.auto_turns_var.get() or 6),
            stop_phrase=self.stop_phrase_var.get(),
            stream=self.stream_var.get(),
            code_runner_enabled=self.code_runner_var.get(),
            openai_temperature=self.openai_temp_var.get(),
            anthropic_temperature=self.anthropic_temp_var.get(),
            gemini_temperature=self.gemini_temp_var.get(),
            openai_top_p=self.openai_topp_var.get(),
            anthropic_top_p=self.anthropic_topp_var.get(),
            gemini_top_p=self.gemini_topp_var.get(),
            openai_temperature_enabled=self.openai_temp_enabled_var.get(),
            anthropic_temperature_enabled=self.anthropic_temp_enabled_var.get(),
            gemini_temperature_enabled=self.gemini_temp_enabled_var.get(),
            openai_top_p_enabled=self.openai_topp_enabled_var.get(),
            anthropic_top_p_enabled=self.anthropic_topp_enabled_var.get(),
            gemini_top_p_enabled=self.gemini_topp_enabled_var.get(),
            ollama_temperature=self.ollama_temp_var.get(),
            ollama_top_p=self.ollama_topp_var.get(),
            ollama_temperature_enabled=self.ollama_temp_enabled_var.get(),
            ollama_top_p_enabled=self.ollama_topp_enabled_var.get(),
            active_plugins=active_plugins,
            active_memory_cells=[cell.cell_id for cell in list_memory_cells() if cell.enabled],
            active_pack_id=self._get_active_pack_id(),
            enabled_providers=[
                provider.value
                for provider, var in (
                    (ProviderName.OPENAI, self.openai_enabled_var),
                    (ProviderName.ANTHROPIC, self.anthropic_enabled_var),
                    (ProviderName.GEMINI, self.gemini_enabled_var),
                    (ProviderName.OLLAMA, self.ollama_enabled_var),
                )
                if var.get()
            ],
            participant_order=list(getattr(self._vm.config, "participant_order", ["openai", "anthropic", "gemini"])),
            turn_policy=self.turn_policy_var.get(),
            routing_mode=self.routing_mode_var.get(),
            fallback_provider=self.fallback_provider_var.get(),
            retry_failed_turn_once=self.retry_failed_turn_once_var.get(),
            max_spend_usd=self.max_spend_var.get(),
        )

    def _gather_config(self) -> ProgramSettings:
        raw = self._read_view_input()
        cfg = self._vm.build_config(raw)
        self._cfg = cfg
        return cfg

    def _apply_and_save_new_config(self, new_cfg: ProgramSettings) -> None:
        """Single handoff path for applying + persisting a new config.

        Used by SettingsDialog and DoD overlay to commit their draft state
        into the authoritative parent state in one explicit step.
        Calls _apply_config to fully sync all parent Tk vars and UI.
        """
        self._settings_ctrl.commit_draft(new_cfg)
        self._settings_ctrl.save()
        self._apply_config(new_cfg)

    def _apply_coastal_theme(self) -> None:
        """Apply Coastal Blues accent theme via ttk.Style.

        B4 Step 8D — uses standard ttk.Style.configure/map only.
        B4.1 Corrective — theme_use("clam") MUST be called before any widgets.
        The Vista/Win32 theme ignores style.map() background overrides.
        """
        style = ttk.Style()
        # CRITICAL: Set theme baseline before custom styling.
        # Vista theme swallows style.map() background overrides for tabs.
        try:
            style.theme_use("clam")
        except tk.TclError:
            style.theme_use("default")

        # Notebook tabs — inverted active: dark bg + white text for selected
        style.configure("TNotebook", background="#E1EEF5")
        style.configure("TNotebook.Tab",
            background="#C5D9E8", foreground="#012A4A", padding=[10, 5])
        style.map("TNotebook.Tab",
            background=[("selected", DEFAULT_TAB_COLORS["active_bg"]), ("active", "#B8D4E8")],
            foreground=[("selected", DEFAULT_TAB_COLORS["active_fg"]), ("active", "#012A4A")])

        # Provider-specific tab styles (for inner provider notebooks)
        for prov_name, colors in PROVIDER_COLORS.items():
            style_name = f"{prov_name}.TNotebook.Tab"
            style.configure(style_name,
                background="#C5D9E8", foreground="#012A4A", padding=[10, 5])
            style.map(style_name,
                background=[("selected", colors["active_bg"]), ("active", "#B8D4E8")],
                foreground=[("selected", colors["active_fg"]), ("active", "#012A4A")])
        # Buttons
        style.configure("TButton",
            background="#468FAF", foreground="#012A4A", padding=[6, 3])
        style.map("TButton",
            background=[("active", "#2A6F97"), ("pressed", "#014F86")],
            foreground=[("active", "#ffffff"), ("pressed", "#ffffff")])
        # LabelFrames (control plane sections)
        style.configure("TLabelframe", background="#f5f8fc")
        style.configure("TLabelframe.Label",
            background="#f5f8fc", foreground="#01497C",
            font=("Segoe UI", 9, "bold"))
        # Frames and labels
        style.configure("TFrame", background="#f5f8fc")
        style.configure("TLabel", background="#f5f8fc", foreground="#012A4A")
        style.configure("TCheckbutton", background="#f5f8fc", foreground="#012A4A")
        # Comboboxes
        style.configure("TCombobox",
            fieldbackground="#ffffff", foreground="#012A4A",
            selectbackground="#89C2D9")
        # Heading style for section titles
        style.configure("Heading.TLabel",
            foreground="#01497C", font=("Segoe UI", 11, "bold"),
            background="#f5f8fc")

    def _build_ui(self) -> None:
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        self._build_menu_bar()
        self._build_sidebar()
        self._build_main()
        self._build_control_plane()


    def _build_control_plane(self) -> None:
        """Right-side vertical control panel — provider controls, diagnostics, setup."""
        cp = ttk.Frame(self, padding=(4, 8, 8, 8), width=260)
        cp.grid(row=0, column=2, sticky="nsew")
        cp.grid_propagate(False)
        cp.columnconfigure(0, weight=1)

        # --- Provider Enable/Disable ---
        prov_frame = ttk.LabelFrame(cp, text="Providers", padding=4)
        prov_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        for _prov, var, label in (
            (ProviderName.OPENAI, self.openai_enabled_var, "OpenAI"),
            (ProviderName.ANTHROPIC, self.anthropic_enabled_var, "Anthropic"),
            (ProviderName.GEMINI, self.gemini_enabled_var, "Gemini"),
            (ProviderName.OLLAMA, self.ollama_enabled_var, "Ollama (local)"),
        ):
            ttk.Checkbutton(
                prov_frame, text=label, variable=var,
                command=self._sync_provider_buttons,
            ).pack(anchor="w")

        # --- Active Models ---
        model_frame = ttk.LabelFrame(cp, text="Active Models", padding=4)
        model_frame.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self._cp_model_labels: dict[str, ttk.Label] = {}
        for prov, var in (
            ("OpenAI", self.openai_model_var),
            ("Anthropic", self.anthropic_model_var),
            ("Gemini", self.gemini_model_var),
            ("Ollama", self.ollama_model_var),
        ):
            row_f = ttk.Frame(model_frame)
            row_f.pack(fill="x", pady=1)
            ttk.Label(row_f, text=f"{prov}:", width=10, anchor="w").pack(side="left")
            lbl = ttk.Label(row_f, textvariable=var, foreground="#555")
            lbl.pack(side="left", fill="x", expand=True)
            self._cp_model_labels[prov.lower()] = lbl

        # --- Bridge Controls ---
        bridge_frame = ttk.LabelFrame(cp, text="Bridge Mode", padding=4)
        bridge_frame.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        bf_row1 = ttk.Frame(bridge_frame)
        bf_row1.pack(fill="x")
        ttk.Label(bf_row1, text="Policy:").pack(side="left")
        ttk.Label(bf_row1, textvariable=self.turn_policy_var, foreground="#555").pack(side="left", padx=4)
        bf_row2 = ttk.Frame(bridge_frame)
        bf_row2.pack(fill="x", pady=2)
        ttk.Label(bf_row2, text="Routing:").pack(side="left")
        ttk.Label(bf_row2, textvariable=self.routing_mode_var, foreground="#555").pack(side="left", padx=4)
        bf_row3 = ttk.Frame(bridge_frame)
        bf_row3.pack(fill="x")
        ttk.Label(bf_row3, text="Max turns:").pack(side="left")
        ttk.Label(bf_row3, textvariable=self.auto_turns_var, foreground="#555").pack(side="left", padx=4)

        # --- Session Diagnostics ---
        diag_frame = ttk.LabelFrame(cp, text="Session", padding=4)
        diag_frame.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        for label, var in (
            ("Status:", self.status_var),
            ("Tokens:", self.token_label if hasattr(self, "token_label") else None),
            ("Cost:", self.cost_total_var),
            ("Last turn:", self.cost_last_turn_var),
        ):
            row_f = ttk.Frame(diag_frame)
            row_f.pack(fill="x", pady=1)
            ttk.Label(row_f, text=label, width=10, anchor="w").pack(side="left")
            if var is not None and isinstance(var, tk.StringVar):
                ttk.Label(row_f, textvariable=var, foreground="#555").pack(side="left", fill="x", expand=True)

        # --- Session Goal (display-only) ---
        goal_frame = ttk.LabelFrame(cp, text="Session Goal", padding=4)
        goal_frame.grid(row=4, column=0, sticky="nsew", pady=(0, 6))
        cp.rowconfigure(4, weight=1)
        self._cp_goal_text = tk.Text(goal_frame, wrap=tk.WORD, height=4, state=tk.DISABLED, bg="#f5f5f5")
        self._cp_goal_text.pack(fill="both", expand=True)

        # --- Conversation Setup Button ---
        ttk.Button(
            cp, text="Conversation Setup...",
            command=self._open_dod_overlay,
        ).grid(row=5, column=0, sticky="ew", pady=(0, 4))

    def _build_menu_bar(self) -> None:
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Save Config", command=self.save_current_config)
        file_menu.add_separator()
        file_menu.add_command(label="Export Profile (No Secrets)…", command=self.export_profile_no_secrets)
        file_menu.add_command(label="Import Profile…", command=self.import_profile)
        file_menu.add_command(label="Export Transcript (Markdown)…", command=self.export_md)
        file_menu.add_command(label="Export Transcript (JSONL)…", command=self.export_jsonl)
        file_menu.add_separator()
        file_menu.add_command(label="Quit", command=self._shutdown)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="Settings & Prompts…", command=self._open_settings)
        edit_menu.add_separator()
        edit_menu.add_command(label="Copy Transcript (Markdown)", command=self._copy_transcript_markdown)
        edit_menu.add_separator()
        edit_menu.add_command(label="Delete Current Session (DB Wipe)", command=self._wipe_current_session)
        menubar.add_cascade(label="Edit", menu=edit_menu)

        reader_menu = tk.Menu(menubar, tearoff=0)
        reader_menu.add_command(label="Speak Selection", command=self._speak_transcript_selection)
        reader_menu.add_command(label="Speak Last Turn", command=self._speak_last_turn)
        reader_menu.add_command(label="Stop Audio", command=self._stop_tts)
        menubar.add_cascade(label="Reader", menu=reader_menu)

        view_menu = tk.Menu(menubar, tearoff=0)
        view_menu.add_command(label="Preview Compiled Prompts…", command=self.preview_compiled_prompts)
        view_menu.add_separator()
        view_menu.add_command(label="Refresh Model Catalog", command=self._refresh_model_catalog)
        menubar.add_cascade(label="View", menu=view_menu)

        run_menu = tk.Menu(menubar, tearoff=0)
        run_menu.add_command(label="Launch Worker Session…", command=self._launch_worker_session)
        menubar.add_cascade(label="Run", menu=run_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="Live Log…", command=self._show_live_log_window)
        help_menu.add_command(label="Debug Snapshot…", command=self._show_debug_snapshot)
        help_menu.add_separator()
        help_menu.add_command(label="Environment…", command=self._show_env_diagnostics)
        help_menu.add_separator()
        help_menu.add_command(label="About ATTICUS…", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.config(menu=menubar)

        # beta.2: Register major UI components for introspection
        from core.component_identity import register_component
        register_component("main_window", category="ui", module="ui.app",
                           purpose="Primary application window", symbol_name="App")
        register_component("menu_file", category="ui", module="ui.app",
                           purpose="File menu (save, export, quit)")
        register_component("menu_help", category="ui", module="ui.app",
                           purpose="Help menu (live log, debug, environment)")

    def _build_sidebar(self) -> None:
        sb = ttk.Frame(self, padding=(8, 8, 4, 8), width=220)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.rowconfigure(2, weight=1)
        sb.columnconfigure(0, weight=1)
        sb.grid_propagate(False)

        ttk.Label(sb, text="Sessions", font=("", 10, "bold")).grid(row=0, column=0, sticky="w")
        bf = ttk.Frame(sb)
        bf.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(bf, text="+ New", command=self._new_session, width=8).pack(side="left")
        ttk.Button(bf, text="Load", command=self._load_selected_session, width=7).pack(side="left", padx=2)
        ttk.Button(bf, text="⋯", command=self._session_menu, width=3).pack(side="left")

        self.session_listbox = tk.Listbox(
            sb,
            selectmode=tk.SINGLE,
            font=("Consolas", 9),
            activestyle="none",
            borderwidth=1,
            relief="sunken",
        )
        self.session_listbox.grid(row=2, column=0, sticky="nsew", pady=(6, 0))
        self.session_listbox.bind("<Double-Button-1>", lambda _: self._load_selected_session())

    def _build_main(self) -> None:
        main = ttk.Frame(self, padding=(4, 8, 8, 8))
        main.grid(row=0, column=1, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)

        top = ttk.Frame(main)
        top.grid(row=0, column=0, sticky="nsew")
        top.columnconfigure(0, weight=1)
        self._build_cost_panel(top)

        tf = ttk.LabelFrame(main, text="Transcript", padding=8)
        tf.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        tf.columnconfigure(0, weight=1)
        tf.rowconfigure(1, weight=1)

        transcript_tools = ttk.Frame(tf)
        transcript_tools.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Button(transcript_tools, text="Copy to Clipboard", command=self._copy_transcript_markdown).pack(side="left")
        ttk.Button(transcript_tools, text="Speak Selection", command=self._speak_transcript_selection).pack(side="left", padx=(6, 0))
        ttk.Button(transcript_tools, text="Speak Last Turn", command=self._speak_last_turn).pack(side="left", padx=(6, 0))
        ttk.Button(transcript_tools, text="Stop Audio", command=self._stop_tts).pack(side="left", padx=(6, 0))
        ttk.Button(transcript_tools, text="Clear Transcript View", command=self._clear_transcript_view).pack(side="left", padx=(18, 0))

        self.transcript_text = scrolledtext.ScrolledText(
            tf, wrap=tk.WORD, state=tk.DISABLED, font=("Consolas", 10),
            bg="#ffffff", fg="#1a1a1a",  # explicit colors for cross-platform consistency
        )
        self.transcript_text.grid(row=1, column=0, sticky="nsew")
        # Stable mark for the committed-content boundary.  RIGHT gravity
        # means it stays at the end of committed content even as preview
        # text is inserted after it — Tk marks are immune to the index
        # drift that plain string positions suffer during rapid redraws.
        self.transcript_text.mark_set(self._committed_end_mark, "1.0")
        self.transcript_text.mark_gravity(self._committed_end_mark, "left")
        for tag, color in (
            ("user", "#0b5cad"),
            ("openai", "#066b4f"),
            ("anthropic", "#7a3e00"),
            ("gemini", "#4a3cff"),
            ("ollama", "#ff6600"),
            ("system", "#888888"),
            ("plugin", "#6b006b"),
            ("streaming", "#999900"),
        ):
            self.transcript_text.tag_configure(tag, foreground=color)
        self.transcript_text.tag_configure("system", foreground="#888888", font=("Consolas", 9))
        self.transcript_text.tag_configure("header", font=("Consolas", 10, "bold"))
        self.transcript_text.tag_configure("tts_highlight", background="#4a4a4a", foreground="#ffffff")

        # ── Transcript context menu ──────────────────────────────────────
        self._transcript_context_menu = tk.Menu(self.transcript_text, tearoff=0)
        self._transcript_context_menu.add_command(
            label="Copy to Clipboard", command=self._copy_transcript_markdown,
        )
        self._transcript_context_menu.add_separator()
        self._transcript_context_menu.add_command(
            label="Speak Selection", command=self._speak_transcript_selection,
        )
        self._transcript_context_menu.add_command(
            label="Speak Last Turn", command=self._speak_last_turn,
        )
        self._transcript_context_menu.add_command(
            label="Stop Audio", command=self._stop_tts,
        )
        self.transcript_text.bind("<Button-3>", self._show_transcript_context_menu)
        self.transcript_text.bind("<Button-2>", self._show_transcript_context_menu)

        bot = ttk.Frame(main, padding=(0, 6, 0, 0))
        bot.grid(row=2, column=0, sticky="nsew")
        bot.columnconfigure(0, weight=1)

        # ── Session Objective (System Protocol) — Part 1 relocation ──────
        obj_frame = ttk.LabelFrame(bot, text="Session Objective (System Protocol)", padding=6)
        obj_frame.grid(row=0, column=0, sticky="nsew")
        obj_frame.columnconfigure(0, weight=1)
        self._objective_text = scrolledtext.ScrolledText(obj_frame, height=3, wrap=tk.WORD, font=("Consolas", 10))
        self._objective_text.grid(row=0, column=0, sticky="nsew")
        self._objective_text.insert("1.0", self.objective_var.get())
        # Sync objective_text → objective_var on key release (safe, no <<Modified>> trap)
        self._objective_text.bind("<KeyRelease>", self._sync_objective_from_text)

        inf = ttk.LabelFrame(bot, text="Chat Input (User Turn)", padding=8)
        inf.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        inf.columnconfigure(0, weight=1)
        self.input_text = scrolledtext.ScrolledText(inf, height=6, wrap=tk.WORD)
        self.input_text.grid(row=0, column=0, columnspan=12, sticky="nsew")

        btnf = ttk.Frame(inf)
        btnf.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        for i in range(10):
            btnf.columnconfigure(i, weight=1)

        btns = [
            ("→ OpenAI", self.send_to_openai),
            ("→ Claude", self.send_to_anthropic),
            ("→ Gemini", self.send_to_gemini),
            ("→ Ollama", self.send_to_ollama),
            ("Bridge step", self.bridge_step),
            ("Bridge auto", self.bridge_auto),
        ]
        for col, (label, cmd) in enumerate(btns):
            btn = ttk.Button(btnf, text=label, command=cmd)
            btn.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 3, 3))
            if label == "→ OpenAI":
                self.send_openai_btn = btn
            elif label == "→ Claude":
                self.send_anthropic_btn = btn
            elif label == "→ Gemini":
                self.send_gemini_btn = btn
            elif label == "→ Ollama":
                self.send_ollama_btn = btn
            elif label == "Bridge step":
                self.bridge_step_btn = btn
            elif label == "Bridge auto":
                self.bridge_auto_btn = btn

        self.stop_btn = ttk.Button(btnf, text="■ Stop", command=self.stop_auto, state=tk.DISABLED)
        self.stop_btn.grid(row=0, column=len(btns), sticky="ew", padx=3)
        ttk.Button(btnf, text="Run plugin", command=self._run_active_plugins).grid(row=0, column=len(btns) + 1, sticky="ew", padx=3)
        ttk.Button(btnf, text="Clear Input", command=self._clear_input).grid(row=0, column=len(btns) + 2, sticky="ew", padx=3)
        ttk.Button(btnf, text="📎 Attach", command=self._attach_file).grid(row=0, column=len(btns) + 3, sticky="ew", padx=3)

        plugf = ttk.LabelFrame(bot, text="Plugins", padding=6)
        plugf.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        self.plugin_vars: dict[str, tk.BooleanVar] = {}
        for i, pinfo in enumerate(list_plugin_infos()):
            v = tk.BooleanVar(value=False)
            self.plugin_vars[pinfo.name] = v
            label = f"⚠ {pinfo.name}" if pinfo.requires_code_runner else pinfo.name
            ttk.Checkbutton(plugf, text=label, variable=v).grid(row=0, column=i, sticky="w", padx=(0, 14))
            ttk.Label(
                plugf,
                text=pinfo.description[:60],
                foreground="#666",
                font=("", 8),
            ).grid(row=1, column=i, sticky="w", padx=(0, 14))

        ttk.Checkbutton(
            plugf,
            text="⚠ Enable Code Runner (UNSAFE — trusted input only, set ATTICUS_ENABLE_CODE_RUNNER=1)",
            variable=self.code_runner_var,
        ).grid(row=2, column=0, columnspan=6, sticky="w", pady=(4, 0))

        statf = ttk.Frame(main)
        statf.grid(row=3, column=0, sticky="ew", pady=(4, 0))
        statf.columnconfigure(0, weight=1)
        ttk.Label(statf, textvariable=self.status_var, anchor="w", relief="sunken", padding=(4, 2)).grid(row=0, column=0, sticky="ew")
        ttk.Label(statf, textvariable=self.engine_state_var, anchor="center", relief="sunken", padding=(4, 2), width=10).grid(row=0, column=1, sticky="ew")
        ttk.Label(statf, textvariable=self.last_metrics_var, anchor="e", relief="sunken", padding=(4, 2), width=34).grid(row=0, column=2, sticky="ew")
        self.token_label = ttk.Label(statf, text="tokens: 0", anchor="e", relief="sunken", padding=(4, 2), width=18)
        self.token_label.grid(row=0, column=3, sticky="ew")

    def _build_cost_panel(self, parent: ttk.Frame) -> None:
        ribbon = tk.Frame(
            parent,
            bg="#111827",
            highlightthickness=1,
            highlightbackground="#1f2937",
            padx=8,
            pady=6,
        )
        ribbon.grid(row=0, column=0, sticky="ew")
        for col in range(7):
            ribbon.columnconfigure(col, weight=0)
        ribbon.columnconfigure(7, weight=1)

        _bg = "#111827"
        _font = ("Segoe UI", 8)

        tk.Label(ribbon, text="SESSION", fg="#93c5fd", font=("Segoe UI", 8, "bold"), bg=_bg).grid(row=0, column=0, sticky="w")
        tk.Label(ribbon, textvariable=self.cost_total_var, fg="#34d399", font=("Segoe UI", 14, "bold"), bg=_bg).grid(row=0, column=1, sticky="w", padx=(6, 16))
        tk.Label(ribbon, textvariable=self.cost_last_turn_var, fg="#e5e7eb", bg=_bg, font=_font).grid(row=0, column=2, sticky="w", padx=(0, 16))
        tk.Label(ribbon, textvariable=self.cost_input_var, fg="#9ca3af", bg=_bg, font=_font).grid(row=0, column=3, sticky="w", padx=(0, 12))
        tk.Label(ribbon, textvariable=self.cost_output_var, fg="#9ca3af", bg=_bg, font=_font).grid(row=0, column=4, sticky="w", padx=(0, 16))
        tk.Label(
            ribbon,
            text="Edit \u2192 Settings & Prompts for models, keys, runtime config.",
            fg="#6b7280", bg=_bg, font=("Segoe UI", 7),
        ).grid(row=0, column=7, sticky="e")

    def _refresh_session_list(self, *, force: bool = False) -> None:
        sessions = self._store.list_sessions()
        fingerprint = tuple((s.id, s.name) for s in sessions)
        if not force and hasattr(self, "_session_fingerprint") and fingerprint == self._session_fingerprint:
            return
        self._session_fingerprint = fingerprint
        self._vm.set_sessions(sessions)
        self.session_listbox.delete(0, tk.END)
        for s in self._vm.sessions:
            self.session_listbox.insert(tk.END, s.name)

    def _new_session(self) -> None:
        name = simpledialog.askstring("New session", "Session name:", parent=self)
        if not name:
            return
        with bind_trace(actor="operator"):
            log.info("New session requested: %r", name)
            sid = self._svc.new_session(name, self.objective_var.get())
            # Persist the currently selected memory pack for this session
            pack_id = self._get_active_pack_id()
            if pack_id:
                self._store.update_session_pack_id(sid, pack_id)
            session = self._store.get_session(sid)
        if session is None:
            self._set_status("Failed to create session.")
            return
        self._vm.on_session_created(session)
        self._restore_cost_state()
        self._update_token_label()
        self._refresh_cost_dashboard()
        self._render_transcript(full_rebuild=True)
        self._refresh_session_list()
        self._set_status(self._vm.status)

    def _load_selected_session(self) -> None:
        sel: tuple[int, ...] = self.session_listbox.curselection()  # type: ignore[no-untyped-call]
        if not sel:
            return

        # B4: Same-session reload guard — don't overwrite live counters
        session_index = sel[0]
        if (self._vm.selected_session_index is not None
                and self._vm.selected_session_index == session_index
                and self._svc.session_id):
            log.debug("Session reload guard: already on session index %d, skipping", session_index)
            return

        # B4: Auto-save current session config/usage before switching
        if self._svc.session_id:
            self.save_current_config()
            log.debug(
                "Session switch: auto-saved session %s, spend=%.4f, tokens=%d",
                self._svc.session_id, self._vm.total_cost_usd, self._vm.total_tokens,
            )

        session = self._vm.select_session_index(session_index)
        if session is None:
            return
        with bind_trace(session_id=session.id, actor="operator"):
            log.info("Loading session: %s", session.id)
            turns = self._svc.load_session(session.id)
        self._vm.on_session_loaded(session, turns)
        self._restore_cost_state()
        self.objective_var.set(self._vm.config.objective)
        # Sync objective text widget from updated var
        if hasattr(self, "_objective_text"):
            self._objective_text.delete("1.0", tk.END)
            self._objective_text.insert("1.0", self._vm.config.objective)
        # Sync pack combobox with the session's persisted pack
        if session.active_pack_id:
            pack = get_cell_pack(session.active_pack_id)
            if pack:
                self.active_pack_var.set(pack.name)
                self._update_pack_label()
        self._update_token_label()
        self._refresh_cost_dashboard()
        self._render_transcript(full_rebuild=True)
        self._set_status(self._vm.status)

    def _session_menu(self) -> None:
        sel: tuple[int, ...] = self.session_listbox.curselection()  # type: ignore[no-untyped-call]
        if not sel:
            messagebox.showinfo("No selection", "Select a session first.")
            return
        session = self._vm.select_session_index(sel[0])
        if session is None:
            return
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Rename…", command=lambda: self._rename_session(session))
        menu.add_command(label="Delete…", command=lambda: self._delete_session(session))
        menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    def _rename_session(self, session: SessionInfo) -> None:
        new_name = simpledialog.askstring("Rename", "New name:", initialvalue=session.name, parent=self)
        if new_name and new_name != session.name:
            self._store.rename_session(session.id, new_name)
            self._refresh_session_list()

    def _delete_session(self, session: SessionInfo) -> None:
        if messagebox.askyesno("Delete", f"Delete session '{session.name}'?"):
            self._store.delete_session(session.id)
            if self._svc.session_id == session.id:
                self._svc.clear_transcript()
                self._vm.on_transcript_cleared()
                if hasattr(self, "_cost_service"):
                    self._cost_service.reset()
                self.input_text.delete("1.0", tk.END)
                self._refresh_cost_dashboard()
                self._render_transcript(full_rebuild=True)
            self._refresh_session_list()
            self._update_token_label()

    def _render_transcript(self, *, full_rebuild: bool = False) -> None:
        """Render committed transcript into the ScrolledText widget.

        D130: Uses unified formatter, filters internal turns, adds
        (From Worker) prefix at render-time for worker-sourced turns.

        After rendering, the ``committed_end`` Tk mark is moved so that
        ``_render_active_tail()`` knows where the stable region ends.

        B4 Hotfix (P0): This method must NEVER be called while a stream
        is actively pending.  If it is, the prior pattern of calling
        cancel_stream() would kill the live stream mid-flight, causing
        the duplication bug where preview fragments get tattooed into
        the committed transcript.
        """
        # B4 Hotfix (P0): Guard against render-during-stream.
        # If a stream is active, do NOT cancel it — that kills live data.
        # Instead, log a warning and return without touching the transcript.
        if self._transcript_mgr.is_streaming:
            log.warning(
                "P0 guard: _render_transcript() called during active stream "
                "(provider=%s, pending_len=%d) — skipping to prevent duplication",
                self._transcript_mgr.active_provider,
                len(self._transcript_mgr.pending_text),
            )
            return
        turns = self._svc.get_transcript()

        # A1.2: Remove stale preview content left by _render_active_tail()
        # before the fast-path append or full rebuild proceeds.
        self.transcript_text.config(state=tk.NORMAL)
        self.transcript_text.delete(self._committed_end_mark, "end-1c")
        self.transcript_text.config(state=tk.DISABLED)

        # Part 2: filter internal turns unless debug mode
        visible_turns = [
            t for t in turns
            if self._transcript_debug_mode or t.visibility != "internal"
        ]

        already = len(self._transcript_turn_ranges)

        # Fast path: append only new turns when prior content is unchanged
        if (
            not full_rebuild
            and already > 0
            and already <= len(visible_turns)
            and all(
                visible_turns[i].text == self._transcript_turn_ranges[i].speak_text
                for i in range(already)
            )
        ):
            self.transcript_text.config(state=tk.NORMAL)
            for idx in range(already, len(visible_turns)):
                turn = visible_turns[idx]
                self._render_single_turn(turn, idx)
            self.transcript_text.mark_set(self._committed_end_mark, tk.END)
            self.transcript_text.config(state=tk.DISABLED)
            self.transcript_text.see(tk.END)
            return

        # Full rebuild path
        self._transcript_turn_ranges = []
        self.transcript_text.config(state=tk.NORMAL)
        self.transcript_text.delete("1.0", tk.END)
        for idx, turn in enumerate(visible_turns):
            self._render_single_turn(turn, idx)
        self.transcript_text.mark_set(self._committed_end_mark, tk.END)
        self.transcript_text.config(state=tk.DISABLED)
        self.transcript_text.see(tk.END)

    def _render_single_turn(self, turn: Turn, idx: int) -> None:
        """Render one turn into the transcript widget using the unified formatter.

        Part 4 (D130): worker-sourced turns get a render-time (From Worker) prefix.
        This prefix is NOT persisted — it is idempotent on re-render.
        """
        tag = turn.speaker.value
        # Part 1: use unified formatter for header
        header = format_turn_header(turn)

        # Part 4: render-time worker prefix (not persisted)
        if turn.text.startswith("[from worker:") or turn.text.startswith("[worker:"):
            header = f"(From Worker) {header}"

        if turn.token_count:
            header += f"  ({turn.token_count} tok)"
        header += "\n"

        self.transcript_text.insert(tk.END, header, ("header", tag))
        turn_tag = f"turn_{idx}"
        self.transcript_text.insert(tk.END, turn.text + "\n\n", (tag, turn_tag))
        self._transcript_turn_ranges.append(
            TranscriptTurnRange(
                sequence=idx,
                speaker=turn.speaker,
                tag_name=turn_tag,
                speak_text=turn.text.strip(),
            )
        )

    def _render_active_tail(self) -> None:
        """Re-render only the pending streaming turn from TranscriptManager.

        Deletes everything after the ``committed_end`` Tk mark and renders
        the current pending turn using the same ``_render_single_turn()``
        path as committed turns.  The mark is stable across insertions
        (LEFT gravity), so rapid chunk arrivals cannot cause index drift
        or duplicate headers.
        """
        if not self._transcript_mgr.is_streaming:
            return
        pending_turn = self._transcript_mgr.get_renderable_turns()[-1]
        pending_idx = len(self._transcript_turn_ranges)

        self.transcript_text.config(state=tk.NORMAL)
        # Delete from committed boundary to end of content (not tk.END,
        # which can include the implicit trailing newline).
        self.transcript_text.delete(self._committed_end_mark, "end-1c")
        # Render through the canonical path — same formatting as DB turns.
        saved = list(self._transcript_turn_ranges)
        self._render_single_turn(pending_turn, pending_idx)
        # Restore turn ranges — the pending turn is not committed.
        self._transcript_turn_ranges = saved
        self.transcript_text.config(state=tk.DISABLED)
        self.transcript_text.see(tk.END)

    def _set_status(self, msg: str) -> None:
        self.status_var.set(msg)
        log.info("Status: %s", msg)

    def _update_token_label(self) -> None:
        self.token_label.config(text=f"tokens: {self._vm.total_tokens:,}")

    def _restore_cost_state(self) -> None:
        self._cost_service.restore(
            total_input_tokens=self._vm.total_input_tokens,
            total_output_tokens=self._vm.total_output_tokens,
            session_total_cost=max(0.0, self._vm.total_cost_usd - self._vm.total_tts_cost_usd),
        )
        self._cost_service.total_tts_cost_usd = self._vm.total_tts_cost_usd
        self._cost_service.total_tts_input_tokens = self._vm.total_tts_input_tokens
        self._last_turn_cost_usd = 0.0

    def _persist_session_usage(self) -> None:
        if not self._svc.session_id:
            return
        self._store.update_session_usage(
            self._svc.session_id,
            total_tokens=self._vm.total_tokens,
            total_input_tokens=self._vm.total_input_tokens,
            total_output_tokens=self._vm.total_output_tokens,
            total_cost_usd=self._cost_service.grand_total_cost_usd,
            total_tts_cost_usd=self._cost_service.total_tts_cost_usd,
            total_tts_input_tokens=self._cost_service.total_tts_input_tokens,
        )

    def _refresh_cost_dashboard(self) -> None:
        tts_cost = self._cost_service.total_tts_cost_usd
        total = self._cost_service.grand_total_cost_usd
        tts_note = f" (TTS ${tts_cost:,.4f})" if tts_cost > 0 else ""
        self.cost_total_var.set(f"${total:,.4f}{tts_note}")
        self.cost_last_turn_var.set(f"Last: ${self._last_turn_cost_usd:,.4f}")
        self.cost_input_var.set(f"in: {self._vm.total_input_tokens:,}")
        self.cost_output_var.set(f"out: {self._vm.total_output_tokens:,}")

    def _apply_cost_metrics(self, provider: ProviderName, model_id: str, metrics: TurnMetrics) -> float:
        turn_cost = self._cost_service.add_turn_metrics(provider.value, model_id, metrics)
        self._last_turn_cost_usd = turn_cost
        self._vm.total_input_tokens = self._cost_service.total_input_tokens
        self._vm.total_output_tokens = self._cost_service.total_output_tokens
        self._vm.total_cost_usd = self._cost_service.grand_total_cost_usd
        self._persist_session_usage()
        self._refresh_cost_dashboard()
        return turn_cost

    def _sync_stop_button(self) -> None:
        loop_running = self._loop_engine is not None and self._loop_engine.is_running
        state = tk.NORMAL if (self._vm.request_in_flight or loop_running) else tk.DISABLED
        self.stop_btn.config(state=state)

    def _set_engine_state(self, state: str) -> None:
        self.engine_state_var.set(state)

    # ── R2C: Centralized run-state controller (D126) ─────────────────────

    def _set_run_state(self, state: AppRunState) -> None:
        """Centralized run-state transition.

        Updates the canonical run state and synchronizes all
        execution-affecting controls atomically.
        """
        prev = self._run_state
        self._run_state = state
        idle = state == AppRunState.IDLE

        # Stop button: enabled when anything is running
        self.stop_btn.config(state=tk.DISABLED if idle else tk.NORMAL)

        # Send buttons: enabled only when idle
        btn_state = tk.NORMAL if idle else tk.DISABLED
        for attr in ("send_openai_btn", "send_anthropic_btn", "send_gemini_btn",
                      "send_ollama_btn", "bridge_step_btn", "bridge_auto_btn"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.config(state=btn_state)

        # Sync provider-specific enable/disable on top of idle state
        if idle:
            self._sync_provider_buttons()

        self.engine_state_var.set(state.value)
        # Part 3 (D128): State audit ledger
        log.info("AppRunState: %s → %s", prev.value, state.value)

    def _is_idle(self) -> bool:
        """Check if the app is idle (no execution in progress)."""
        return self._run_state == AppRunState.IDLE

    # ── R1B: Debounced config save (D126) ────────────────────────────────

    def _save_config_debounced(self) -> None:
        """Schedule a config save after the debounce window.

        Multiple rapid calls within _SAVE_DEBOUNCE_MS collapse into
        a single save.
        """
        if self._save_debounce_job is not None:
            self.after_cancel(self._save_debounce_job)
        self._save_debounce_job = self.after(
            _SAVE_DEBOUNCE_MS, self._execute_save,
        )

    def _flush_pending_save(self) -> None:
        """If a debounced save is pending, execute it immediately."""
        if self._save_debounce_job is not None:
            self.after_cancel(self._save_debounce_job)
            self._save_debounce_job = None
            self._execute_save()

    def _execute_save(self) -> None:
        """Internal: perform the actual config save."""
        self._save_debounce_job = None
        self.save_current_config()

    # ── R2D: Worker registry (D126) ──────────────────────────────────────

    def _register_worker(
        self,
        session: WorkerSession,
        window: WorkerWindow | None = None,
    ) -> None:
        """Add a worker session to the parent registry."""
        self._worker_registry[session.session_id] = _WorkerEntry(
            session=session, window=window,
        )
        log.info("Worker registered: %s", session.session_id)

    def _unregister_worker(self, session_id: str) -> None:
        """Remove a worker from the registry on terminal completion."""
        self._worker_registry.pop(session_id, None)
        log.info("Worker unregistered: %s", session_id)

    def _on_worker_complete(self, session_id: str, result: MissionResult | None) -> None:
        """Callback fired by WorkerWindow when a windowed session completes.

        Commits canonical finalized turns from the worker session transcript
        to the parent ConversationService / SQLite.  Discarded sessions are
        NOT merged (semantic constraint from D128).
        """
        entry = self._worker_registry.get(session_id)
        if entry is not None:
            entry.completed = True

        # Transcript merge: only on success (NOT on discard/cancel/fail)
        if result is not None and result.success and result.transcript:
            merged_lines: list[str] = []
            for line in result.transcript:
                if (
                    line.startswith(("[operator", "[error", "[stub]", "Completed "))
                    or not line.strip()
                ):
                    continue
                merged_lines.append(f"[worker:{session_id}] {line}")
            if merged_lines:
                self._svc.add_system_turn(
                    "\n".join(merged_lines),
                    visibility="internal",
                )
                log.info(
                    "Transcript merge COMMITTED: session_id=%s lines=%d (1 turn)",
                    session_id, len(merged_lines),
                )
            else:
                log.info("Transcript merge SKIPPED (no canonical content): session_id=%s", session_id)
        elif result is not None:
            log.info(
                "Transcript merge DISCARDED: session_id=%s success=%s discarded=%s",
                session_id, result.success, result.discarded,
            )

        self._unregister_worker(session_id)
        log.info(
            "Worker completed: session_id=%s success=%s",
            session_id, result.success if result else "N/A",
        )

    def _on_worker_cancel(self, session_id: str) -> None:
        """Callback fired by WorkerWindow on Cancel & Discard.

        Unregisters the worker WITHOUT merging transcript.
        The window closes itself after calling this.
        """
        log.info("Worker CANCELLED (no merge): session_id=%s", session_id)
        entry = self._worker_registry.get(session_id)
        if entry is not None:
            entry.completed = True
        self._unregister_worker(session_id)

    def _on_worker_send_to_main(self, session_id: str, text: str) -> None:
        """Callback fired by WorkerWindow 'Send to Main Chat'.

        Commits the exported text as a system turn in the parent transcript.
        """
        if not text.strip():
            return
        self._svc.add_system_turn(f"[from worker:{session_id}] {text}")
        self._render_transcript()
        log.info(
            "Worker → Main Chat: session_id=%s len=%d",
            session_id, len(text),
        )

    # ── R3: Headless session send (D126) ─────────────────────────────────

    def _start_session_send(self, provider: ProviderName, cfg: ProgramSettings) -> None:
        """Canonical send path: executes via WorkerSession (headless).

        The session runs in its daemon thread.  The parent polls
        for events via after() and renders stream chunks into the
        main transcript.  On completion, the response is committed
        to ConversationService as a standard turn.
        """
        # Trace context for this send — captured by WorkerSession.start()
        # and propagated to the daemon thread.
        with bind_trace(session_id=self._svc.session_id, actor="operator"):
            chunk = WorkChunk(
                chunk_id=_uuid.uuid4().hex[:12],
                parent_job_id="manual-send",
                title=f"Send: {provider.value}",
                objective=cfg.objective,
                context="",
            )

            profile = MissionProfile(
                profile_id=_uuid.uuid4().hex[:12],
                goal=cfg.objective,
                provider=provider.value,
                model=cfg.model_for(provider),
                system_prompt=cfg.system_prompt_for(provider),
                operator_seed_instructions="",
                settings={
                    "max_output_tokens": cfg.max_output_tokens,
                    "context_turns": cfg.context_turns,
                    "stream": cfg.stream,
                },
            )

            adapter = ProviderTurnAdapter(
                provider_name=provider,
                api_key=cfg.key_for(provider),
                model_id=cfg.model_for(provider),
                provider_config=cfg.pcfg_for(provider),
                max_output_tokens=cfg.max_output_tokens,
                context_turns=cfg.context_turns,
                stream=cfg.stream,
                cell_ids=tuple(cfg.active_memory_cells),
            )

            session = WorkerSession(chunk, profile, executor=adapter)

            self._set_run_state(AppRunState.WORKER_RUNNING)
            self._active_session = session
            self._last_run_mode = "manual_provider"
            self._vm.begin_request(provider)
            self._set_status(f"Sending to {provider.value}…")

            if cfg.stream:
                self._transcript_mgr.begin_stream(provider)
                self._render_active_tail()

            session.start()

        self._poll_active_session()

    def _poll_active_session(self) -> None:
        """Drain events from the active headless session.

        D132: TURN_COMPLETED events trigger incremental persistence —
        each autonomous turn is committed to the active conversation
        session_id before the next turn begins.
        """
        if self._shutdown_flag or self._active_session is None:
            return

        session = self._active_session
        events = session.drain_events()
        terminal_handled = False

        for event in events:
            etype = event.event_type
            if etype == OUTPUT_CHUNK:
                text = str(event.payload.get("text", ""))
                is_streaming = bool(event.payload.get("streaming", False))
                if text and is_streaming:
                    self._transcript_mgr.append_chunk(text)
                    self._render_active_tail()

            elif etype == TURN_COMPLETED:
                # D132: Incremental persistence — commit this turn to
                # the active conversation session_id BEFORE the next
                # provider turn begins.  This is the P0 data-loss fix.
                text = str(event.payload.get("text", ""))
                provider_str = str(event.payload.get("provider", ""))
                model_id = str(event.payload.get("model_id", ""))
                _raw_out = event.payload.get("output_tokens", 0)
                output_tokens = int(str(_raw_out))
                _raw_in = event.payload.get("input_tokens")
                input_tok_val = int(str(_raw_in)) if _raw_in is not None else None
                turn_num = int(str(event.payload.get("turn_number", 0)))

                if text.strip():
                    try:
                        provider_name = ProviderName(provider_str)
                    except ValueError:
                        provider_name = ProviderName.OPENAI

                    # Commit the turn — route through TranscriptManager
                    # if a pending stream is active, otherwise fall through
                    # to ConversationService directly (non-streamed turns).
                    if self._transcript_mgr.is_streaming:
                        self._transcript_mgr.finalize_stream(output_tokens)
                    else:
                        self._svc.finalize_stream_turn(provider_name, text, output_tokens)

                    # Cost tracking
                    turn_cost = self._apply_cost_metrics(
                        provider_name,
                        model_id,
                        TurnMetrics(
                            provider=provider_name.value,
                            turn_number=turn_num,
                            success=True,
                            latency_ms=0,
                            token_count=output_tokens,
                            estimated_cost_usd=None,
                            input_tokens=input_tok_val,
                            output_tokens=output_tokens,
                            model_id=model_id,
                        ),
                    )

                    # D132 Part 2: Flush cost to DB after each turn
                    self._persist_session_usage()

                    self.last_metrics_var.set(
                        f"turn {turn_num} {provider_name.value} · {output_tokens} tok · ${turn_cost:.4f}",
                    )
                    self._render_transcript()

                    log.info(
                        "TURN_COMMITTED: session_id=%s provider=%s turn=%d tokens=%d",
                        self._svc.session_id, provider_name.value, turn_num, output_tokens,
                    )

            elif etype == COMPLETED:
                terminal_handled = True
                # D132: Turns were already committed incrementally via
                # TURN_COMPLETED.  The COMPLETED event is now a terminal
                # signal only — no additional turn commit needed.
                result = session.get_result()
                if result is not None and result.success:
                    turns_completed = result.metrics.get("turns_completed", 0)
                    total_out = result.metrics.get("output_tokens", 0)
                    log.info(
                        "Autonomous run COMPLETED: session_id=%s turns=%s tokens=%s",
                        self._svc.session_id, turns_completed, total_out,
                    )

                self._persist_session_usage()
                self._finish_session_send()

            elif etype == ERROR_RAISED:
                terminal_handled = True
                error = str(event.payload.get("error", "Unknown error"))
                self._persist_session_usage()
                self._finish_session_send()
                messagebox.showerror("Provider error", error)

        # Terminal state without explicit event (defensive)
        if session.state in _TERMINAL_STATES and not terminal_handled:
            self._persist_session_usage()
            # B4 Hotfix (P2): Replace generic message with diagnostic detail.
            result = session.get_result()
            if result is not None:
                detail_parts = [
                    f"provider={result.provider}",
                    f"model={result.model_id}",
                    f"finish_reason={result.finish_reason}",
                    f"text_len={len(result.text)}",
                    f"state={session.state.value}",
                ]
                if result.error:
                    detail_parts.append(f"error={result.error}")
                detail = ", ".join(detail_parts)
                if result.text.strip() and not result.error:
                    status_msg = (
                        f"⚠ {result.provider} completed without explicit COMPLETED event "
                        f"({detail})"
                    )
                else:
                    status_msg = f"⚠ Request failed: {detail}"
                log.warning("P2 terminal-without-event: %s", detail)
            else:
                status_msg = f"⚠ Request ended without result (state={session.state.value})"
                log.warning("P2 terminal-without-event: no result, state=%s", session.state.value)
            self._set_status(status_msg)
            self._finish_session_send()
            return

        # Continue polling if still active
        if self._active_session is not None:
            self._session_poll_job = self.after(_POLL_MS, self._poll_active_session)

    def _finish_session_send(self) -> None:
        """Clean up after a headless session send completes."""
        if self._session_poll_job is not None:
            self.after_cancel(self._session_poll_job)
            self._session_poll_job = None
        self._active_session = None
        self._set_run_state(AppRunState.IDLE)

        # A1.4 + B4 Hotfix (P0/P1): Clean up pending stream state.
        # If a pending stream has non-empty text, finalize it so partial
        # content is preserved.  If empty, cancel to prevent ghost entries.
        if self._transcript_mgr.is_streaming:
            partial = self._transcript_mgr.pending_text
            if partial.strip():
                log.info(
                    "P0: finalizing partial stream text (%d chars) in _finish_session_send",
                    len(partial),
                )
                self._transcript_mgr.finalize_stream(token_count=0)
            else:
                log.info("P0: cancelling empty pending stream in _finish_session_send")
                self._transcript_mgr.cancel_stream()

        self._render_transcript()
        self._update_token_label()
        # BUG-001 fix: re-sync VM status from persisted session state so
        # the final status string reflects the actual committed turn count
        # rather than stale on_provider_success() output.
        sid = self._svc.session_id
        if sid:
            session = self._store.get_session(sid)
            if session:
                turns = self._svc.get_transcript()
                self._vm.on_session_loaded(session, turns)
        self._set_status(self._vm.status)

    def _consume_input(self) -> bool:
        """Consume the input field.  Returns True if input was a /command (already handled)."""
        text = self.input_text.get("1.0", tk.END).strip()
        if not text:
            return False
        if is_command(text):
            self.input_text.delete("1.0", tk.END)
            self._handle_command(text)
            return True
        self._svc.add_user_turn(text)
        self._vm.bridge_stop_providers.clear()
        self.input_text.delete("1.0", tk.END)
        self._render_transcript()
        return False

    def _handle_command(self, text: str) -> None:
        """Dispatch a /command and render the result into the transcript."""
        cfg = self._gather_config()
        registry = get_registry()
        transcript = tuple(self._svc.get_transcript())
        result = dispatch_command(
            text,
            config=cfg,
            cell_registry=registry,
            transcript=transcript,
            session_id=self._svc.session_id,
        )
        self._svc.add_user_turn(text)
        self._vm.bridge_stop_providers.clear()
        self._svc.add_system_turn(f"[CMD] {result}")
        self._render_transcript()

    def _validate_provider(self, provider: ProviderName, cfg: ProgramSettings) -> bool:
        model = cfg.model_for(provider)
        if provider == ProviderName.OLLAMA:
            # Ollama is endpoint-based, not key-based
            if not cfg.ollama_endpoint:
                messagebox.showwarning("Missing endpoint", "Enter the Ollama daemon endpoint.")
                return False
        else:
            key = cfg.key_for(provider)
            if not key:
                messagebox.showwarning("Missing key", f"Enter the {provider.value} API key.")
                return False
        if not model:
            messagebox.showwarning("Missing model", f"Enter the {provider.value} model name.")
            return False
        return True

    def _require_idle(self) -> bool:
        if not self._is_idle():
            messagebox.showinfo("Busy", "Wait for the current request to finish.")
            return False
        return True

    def _sync_provider_buttons(self) -> None:
        if hasattr(self, "send_openai_btn"):
            self.send_openai_btn.config(state=tk.NORMAL if self.openai_enabled_var.get() else tk.DISABLED)
        if hasattr(self, "send_anthropic_btn"):
            self.send_anthropic_btn.config(state=tk.NORMAL if self.anthropic_enabled_var.get() else tk.DISABLED)
        if hasattr(self, "send_gemini_btn"):
            self.send_gemini_btn.config(state=tk.NORMAL if self.gemini_enabled_var.get() else tk.DISABLED)
        if hasattr(self, "send_ollama_btn"):
            self.send_ollama_btn.config(state=tk.NORMAL if self.ollama_enabled_var.get() else tk.DISABLED)

    def _populate_model_combo(
        self,
        provider: ProviderName,
        catalog: CatalogResult,
        combo: ttk.Combobox,
        model_var: tk.StringVar,
    ) -> None:
        """Populate a model combobox from a CatalogResult.

        If models have distinct display_names (e.g. Anthropic), the dropdown
        shows display_names and a mapping translates selections back to model_id.
        Otherwise, the dropdown shows model_ids directly.
        """
        has_labels = any(m.display_name != m.model_id for m in catalog.models)
        display_map: dict[str, str] = {"": ""}
        id_to_display: dict[str, str] = {"": ""}
        if has_labels:
            values = [""]
            for m in catalog.models:
                values.append(m.display_name)
                display_map[m.display_name] = m.model_id
                id_to_display[m.model_id] = m.display_name
            combo["values"] = values
        else:
            combo["values"] = [""] + [m.model_id for m in catalog.models]
            for m in catalog.models:
                display_map[m.model_id] = m.model_id
                id_to_display[m.model_id] = m.model_id
        self._model_display_map[provider.value] = display_map
        self._model_id_to_display[provider.value] = id_to_display
        current_id = model_var.get()
        if current_id in id_to_display:
            combo.set(id_to_display[current_id])
        else:
            combo.set("")

    def _model_var_for(self, provider: ProviderName) -> tk.StringVar:
        mapping: dict[ProviderName, tk.StringVar] = {
            ProviderName.OPENAI: self.openai_model_var,
            ProviderName.ANTHROPIC: self.anthropic_model_var,
            ProviderName.GEMINI: self.gemini_model_var,
            ProviderName.OLLAMA: self.ollama_model_var,
        }
        return mapping[provider]

    def _sampler_enabled_var(self, provider: ProviderName, sampler: str) -> tk.BooleanVar:
        mapping: dict[tuple[ProviderName, str], tk.BooleanVar] = {
            (ProviderName.OPENAI, "temperature"): self.openai_temp_enabled_var,
            (ProviderName.ANTHROPIC, "temperature"): self.anthropic_temp_enabled_var,
            (ProviderName.GEMINI, "temperature"): self.gemini_temp_enabled_var,
            (ProviderName.OPENAI, "top_p"): self.openai_topp_enabled_var,
            (ProviderName.ANTHROPIC, "top_p"): self.anthropic_topp_enabled_var,
            (ProviderName.GEMINI, "top_p"): self.gemini_topp_enabled_var,
            (ProviderName.OLLAMA, "temperature"): self.ollama_temp_enabled_var,
            (ProviderName.OLLAMA, "top_p"): self.ollama_topp_enabled_var,
        }
        return mapping[(provider, sampler)]

    def _sampler_value_var(self, provider: ProviderName, sampler: str) -> tk.DoubleVar:
        mapping: dict[tuple[ProviderName, str], tk.DoubleVar] = {
            (ProviderName.OPENAI, "temperature"): self.openai_temp_var,
            (ProviderName.ANTHROPIC, "temperature"): self.anthropic_temp_var,
            (ProviderName.GEMINI, "temperature"): self.gemini_temp_var,
            (ProviderName.OPENAI, "top_p"): self.openai_topp_var,
            (ProviderName.ANTHROPIC, "top_p"): self.anthropic_topp_var,
            (ProviderName.GEMINI, "top_p"): self.gemini_topp_var,
            (ProviderName.OLLAMA, "temperature"): self.ollama_temp_var,
            (ProviderName.OLLAMA, "top_p"): self.ollama_topp_var,
        }
        return mapping[(provider, sampler)]

    def _selected_model_option(self, provider: ProviderName) -> ModelOption:
        combo = self._model_combos.get(provider.value)
        selected = combo.get() if combo is not None else self._model_var_for(provider).get()
        model_id = self._model_display_map.get(provider.value, {}).get(selected, selected)
        if not model_id:
            model_id = self._model_var_for(provider).get()
        return self._catalog.get_model_option(provider, model_id)

    def _set_sampling_widget_state(self, provider: ProviderName, sampler: str, *, enabled: bool) -> None:
        key = (provider, sampler)
        if key not in self._sampling_scales:
            return
        scale = self._sampling_scales[key]
        check = self._sampling_enable_checks[key]
        state_str = "normal" if enabled else "disabled"
        scale.configure(state=state_str)
        check.configure(state=state_str)

    def _install_sampling_guards(self) -> None:
        for provider in ProviderName:
            for sampler in ("temperature", "top_p"):
                variable = self._sampler_enabled_var(provider, sampler)
                variable.trace_add("write", lambda *_args, p=provider: self._on_sampling_toggle(p))

    def _on_sampling_toggle(self, provider: ProviderName) -> None:
        if self._sampler_trace_guard:
            return
        self._refresh_model_capability_state(provider)

    def _refresh_model_capability_state(self, provider: ProviderName) -> None:
        if not self._sampling_scales:
            return  # Settings dialog not open — nothing to update
        option = self._selected_model_option(provider)
        self._sampler_trace_guard = True
        try:
            if not option.supports_sampling:
                for sampler in ("temperature", "top_p"):
                    self._sampler_enabled_var(provider, sampler).set(False)
                    self._sampler_value_var(provider, sampler).set(1.0)
                    self._set_sampling_widget_state(provider, sampler, enabled=False)
                return

            self._set_sampling_widget_state(provider, "temperature", enabled=True)
            self._set_sampling_widget_state(provider, "top_p", enabled=True)

            if option.requires_mutually_exclusive_samplers:
                temp_enabled = self._sampler_enabled_var(provider, "temperature")
                top_p_enabled = self._sampler_enabled_var(provider, "top_p")

                if temp_enabled.get() and top_p_enabled.get():
                    top_p_enabled.set(False)

                if temp_enabled.get():
                    self._set_sampling_widget_state(provider, "top_p", enabled=False)
                elif top_p_enabled.get():
                    self._set_sampling_widget_state(provider, "temperature", enabled=False)
        finally:
            self._sampler_trace_guard = False

    def _on_model_selected(self, provider: ProviderName) -> None:
        """Handle combobox selection — translate display_name back to model_id."""
        combo = self._model_combos.get(provider.value)
        if combo is None:
            return
        display_map = self._model_display_map.get(provider.value, {})
        selected = combo.get()
        model_id = display_map.get(selected, selected)
        var = self._model_var_for(provider)
        var.set(model_id)
        src_lbl = self._model_source_labels.get(provider.value)
        if src_lbl:
            option = self._catalog.get_model_option(provider, model_id)
            info_parts: list[str] = []
            if option.context_window:
                info_parts.append(f"{option.context_window // 1000}K ctx")
            if option.thinking_support:
                info_parts.append("thinking")
            if option.generation:
                info_parts.append(option.generation.value)
            if option.requires_mutually_exclusive_samplers:
                info_parts.append("exclusive samplers")
            elif not option.supports_sampling:
                info_parts.append("sampling disabled")
            if info_parts:
                src_lbl.config(text=f"[{option.source.value}] {' · '.join(info_parts)}")
            else:
                src_lbl.config(text=f"[{option.source.value}]")
        self._refresh_model_capability_state(provider)

    # ─────────────────────────── live log window ────────────────────────────

    def _show_live_log_window(self) -> None:
        if self._log_window is not None and self._log_window.winfo_exists():
            self._log_window.deiconify()
            self._log_window.lift()
            self._log_window.focus_force()
            self._refresh_live_log_window()
            return

        win = tk.Toplevel(self)
        win.title("Atticus Live Log")
        win.geometry("1100x520")
        win.minsize(760, 360)
        win.columnconfigure(0, weight=1)
        win.rowconfigure(2, weight=1)

        # ── Row 0: toolbar (source label + action buttons) ───────────────
        toolbar = ttk.Frame(win, padding=8)
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(0, weight=1)
        ttk.Label(toolbar, text=f"Source: {get_log_file_path()}", foreground="#555").grid(
            row=0, column=0, sticky="w",
        )
        ttk.Button(toolbar, text="Export Log to Markdown…", command=self._export_live_log_markdown).grid(
            row=0, column=3, sticky="e",
        )
        ttk.Button(toolbar, text="Copy to Clipboard", command=self._copy_live_log_clipboard).grid(
            row=0, column=2, sticky="e", padx=(0, 6),
        )
        ttk.Button(toolbar, text="Refresh", command=self._refresh_live_log_window).grid(
            row=0, column=1, sticky="e", padx=(0, 6),
        )

        # ── Row 1: filter checkboxes (D121) ──────────────────────────────
        filter_bar = ttk.Frame(win, padding=(8, 0, 8, 4))
        filter_bar.grid(row=1, column=0, sticky="ew")
        ttk.Label(filter_bar, text="Show:", foreground="#555").pack(side=tk.LEFT, padx=(0, 6))
        for label, var in (
            ("Debug", self._log_show_debug),
            ("Info", self._log_show_info),
            ("Warning", self._log_show_warning),
            ("Error", self._log_show_error),
        ):
            ttk.Checkbutton(
                filter_bar, text=label, variable=var,
                command=self._refresh_live_log_window,
            ).pack(side=tk.LEFT, padx=(0, 8))

        # ── Row 2: log text area ─────────────────────────────────────────
        log_text = scrolledtext.ScrolledText(win, wrap=tk.NONE, state=tk.DISABLED, font=("Consolas", 9))
        log_text.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 8))
        self._log_window = win
        self._log_text = log_text
        win.protocol("WM_DELETE_WINDOW", self._close_live_log_window)
        self._refresh_live_log_window()
        log.info("Opened live log window")

    def _get_filtered_log_lines(self) -> list[str]:
        """Return log lines matching the current filter checkboxes."""
        allowed_levels: set[int] = set()
        if self._log_show_debug.get():
            allowed_levels.add(logging.DEBUG)
        if self._log_show_info.get():
            allowed_levels.add(logging.INFO)
        if self._log_show_warning.get():
            allowed_levels.add(logging.WARNING)
        if self._log_show_error.get():
            allowed_levels.update((logging.ERROR, logging.CRITICAL))
        entries = get_live_log_entries()
        return [e.formatted_text for e in entries if e.level in allowed_levels]

    def _refresh_live_log_window(self) -> None:
        if self._log_window is None or not self._log_window.winfo_exists() or self._log_text is None:
            return
        lines = self._get_filtered_log_lines()
        text = "\n".join(lines)
        self._log_text.config(state=tk.NORMAL)
        self._log_text.delete("1.0", tk.END)
        if text:
            self._log_text.insert("1.0", text)
        self._log_text.config(state=tk.DISABLED)
        self._log_text.see(tk.END)
        if self._log_refresh_job is not None:
            with contextlib.suppress(tk.TclError):  # Tkinter — job may already have fired
                self.after_cancel(self._log_refresh_job)
        self._log_refresh_job = self.after(750, self._refresh_live_log_window)

    def _close_live_log_window(self) -> None:
        if self._log_refresh_job is not None:
            with contextlib.suppress(tk.TclError):  # Tkinter — job may already have fired
                self.after_cancel(self._log_refresh_job)
            self._log_refresh_job = None
        if self._log_window is not None and self._log_window.winfo_exists():
            self._log_window.destroy()
        self._log_window = None
        self._log_text = None

    def _export_live_log_markdown(self) -> None:
        target = filedialog.asksaveasfilename(
            title="Export Live Log (Markdown)",
            defaultextension=".md",
            filetypes=[("Markdown", "*.md")],
            initialfile="atticus_live_log.md",
        )
        if not target:
            return
        lines = self._get_filtered_log_lines()
        export_log_markdown(Path(target), lines=lines)
        self._set_status(f"Live log exported → {target}")
        log.info("Live log exported to %s (%d filtered lines)", target, len(lines))

    def _copy_live_log_clipboard(self) -> None:
        lines = self._get_filtered_log_lines()
        if not lines:
            self._set_status("Live log is empty (or all filtered out).")
            return

        text = "\n".join(lines)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update()
        self._set_status(f"Live log copied to clipboard ({len(lines)} lines).")
        log.info("Live log text copied to system clipboard (%d filtered lines).", len(lines))

    def _show_debug_snapshot(self) -> None:
        """Display an on-demand runtime introspection snapshot."""
        from services.introspection_service import capture_snapshot, format_snapshot_text

        # Gather active worker IDs if registry is available
        worker_ids: tuple[str, ...] = ()
        # The registry is not a singleton in this architecture;
        # just report thread-level info for now.
        snapshot = capture_snapshot(worker_ids=worker_ids)
        text = format_snapshot_text(snapshot)

        dialog = tk.Toplevel(self)
        dialog.title("ATTICUS — Debug Snapshot")
        dialog.geometry("700x550")
        dialog.transient(self)

        body = ttk.Frame(dialog, padding=8)
        body.pack(fill="both", expand=True)
        text_widget = scrolledtext.ScrolledText(body, wrap=tk.WORD, font=("Courier", 9))
        text_widget.pack(fill="both", expand=True)
        text_widget.insert("1.0", text)
        text_widget.config(state="disabled")

        btn_frame = ttk.Frame(dialog, padding=4)
        btn_frame.pack(fill="x")

        def _refresh() -> None:
            s = capture_snapshot(worker_ids=worker_ids)
            t = format_snapshot_text(s)
            text_widget.config(state="normal")
            text_widget.delete("1.0", "end")
            text_widget.insert("1.0", t)
            text_widget.config(state="disabled")

        def _copy() -> None:
            self.clipboard_clear()
            self.clipboard_append(text_widget.get("1.0", "end"))

        ttk.Button(btn_frame, text="Refresh", command=_refresh).pack(side="left", padx=4)
        ttk.Button(btn_frame, text="Copy to Clipboard", command=_copy).pack(side="left", padx=4)
        ttk.Button(btn_frame, text="Close", command=dialog.destroy).pack(side="right", padx=4)

    def _show_env_diagnostics(self) -> None:
        report = get_env_report()
        dialog = tk.Toplevel(self)
        dialog.title("ATTICUS — Environment")
        dialog.geometry("780x600")
        dialog.transient(self)

        body = ttk.Frame(dialog, padding=8)
        body.pack(fill="both", expand=True)
        text_widget = scrolledtext.ScrolledText(body, wrap=tk.WORD)
        text_widget.pack(fill="both", expand=True)

        # Configure warning tag for 32-bit alert
        text_widget.tag_configure("warning", foreground="red", font=("", 10, "bold"))

        arch_bits, arch_linkage = report.architecture
        is_64 = report.is_64bit

        lines = [
            f"ATTICUS version: {report.atticus_version}",
            "",
            "─── Runtime Architecture ───",
            f"Architecture: {arch_bits} ({arch_linkage})",
            f"Pointer size (sys.maxsize): {report.maxsize}",
            f"64-bit status: {'OK' if is_64 else 'WARNING — 32-bit detected'}",
            "",
            "─── Hardware Profile ───",
            f"Hardware Tier: {report.hardware_tier.value}",
            f"Total RAM: {round(report.total_ram_bytes / (1024 ** 3), 2)} GB" if report.total_ram_bytes else "Total RAM: Unknown",
            "",
            "─── Python Environment ───",
            f"Python executable: {report.python_executable}",
            f"Python version: {report.python_version}",
            f"Virtual environment: {report.venv_path or 'none'}",
            f"Pip executable: {report.pip_executable or 'unknown'}",
            f"Pip version: {report.pip_version}",
        ]
        if report.site_packages:
            lines.append("")
            lines.append("─── Site-Packages Paths ───")
            for sp in report.site_packages:
                lines.append(f"  {sp}")
        lines.extend([
            "",
            "─── Package Status ───",
        ])
        for package_name, version in report.packages.items():
            status = version or "MISSING"
            lines.append(f"  {package_name}: {status}")

        rendered = "\n".join(lines)
        text_widget.insert("1.0", rendered)

        # Apply warning highlight for 32-bit
        if not is_64:
            # Find and tag the warning line
            line_idx = next(
                (i for i, line in enumerate(lines) if "WARNING" in line),
                None,
            )
            if line_idx is not None:
                start = f"{line_idx + 1}.0"
                end = f"{line_idx + 1}.end"
                text_widget.tag_add("warning", start, end)

        text_widget.config(state=tk.DISABLED)

        def _copy() -> None:
            self.clipboard_clear()
            self.clipboard_append(rendered)
            self.update()

        btnf = ttk.Frame(dialog, padding=(8, 0, 8, 8))
        btnf.pack(fill="x")
        ttk.Button(btnf, text="Copy to Clipboard", command=_copy).pack(side="right")

    def _show_about(self) -> None:
        """Display the About ATTICUS dialog (TDC-1 Phase 3 UI workload)."""
        from core.types import SCHEMA_VERSION

        dialog = tk.Toplevel(self)
        dialog.title("About ATTICUS")
        dialog.geometry("480x420")
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()

        bg = "#0a0a0a"
        fg = "#33ff33"
        dim = "#1a8a1a"
        dialog.configure(bg=bg)

        # Title
        tk.Label(
            dialog, text="ATTICUS", font=("Courier", 20, "bold"),
            fg=fg, bg=bg,
        ).pack(pady=(20, 4))

        tk.Label(
            dialog, text=f"{APP_VERSION}", font=("Courier", 12),
            fg=fg, bg=bg,
        ).pack()

        tk.Label(
            dialog, text=FRAMEWORK_VERSION, font=("Courier", 10),
            fg=dim, bg=bg,
        ).pack(pady=(2, 12))

        # Separator
        tk.Frame(dialog, bg=dim, height=1).pack(fill=tk.X, padx=30)

        # Operator-facing information
        info_text = (
            f"Multi-Provider AI Orchestrator\n"
            f"Schema Version: {SCHEMA_VERSION}\n"
            f"\n"
            f"Providers: OpenAI · Anthropic · Gemini\n"
            f"Architecture: WorkerSession headless runtime\n"
            f"Persistence: SQLite with audit trail\n"
            f"\n"
            f"─── Public Information ───\n"
            f"\n"
            f"Developer: Jake Dougherty\n"
            f"Published musician · Self-employed researcher\n"
            f"\n"
            f"Built with the ATTICUS three-model pipeline:\n"
            f"  Claude Opus — primary builder\n"
            f"  ChatGPT — instruction author\n"
            f"  Gemini — cold auditor / strategist\n"
        )

        text_widget = tk.Text(
            dialog, font=("Courier", 9), fg=dim, bg=bg,
            height=14, wrap=tk.WORD, bd=0, highlightthickness=0,
            insertbackground=bg,
        )
        text_widget.pack(fill=tk.BOTH, expand=True, padx=20, pady=(12, 8))
        text_widget.insert("1.0", info_text)
        text_widget.configure(state=tk.DISABLED)

        ttk.Button(dialog, text="Close", command=dialog.destroy).pack(pady=(0, 12))

    def send_to_openai(self) -> None:
        if not self._require_idle():
            return
        cfg = self._gather_config()
        if not self._validate_provider(ProviderName.OPENAI, cfg):
            return
        if self._consume_input():
            return  # /command was handled locally
        self._vm.bridge_stop_providers.clear()
        self._start_session_send(ProviderName.OPENAI, cfg)

    def send_to_anthropic(self) -> None:
        if not self._require_idle():
            return
        cfg = self._gather_config()
        if not self._validate_provider(ProviderName.ANTHROPIC, cfg):
            return
        if self._consume_input():
            return
        self._vm.bridge_stop_providers.clear()
        self._start_session_send(ProviderName.ANTHROPIC, cfg)

    def send_to_gemini(self) -> None:
        if not self._require_idle():
            return
        cfg = self._gather_config()
        if not self._validate_provider(ProviderName.GEMINI, cfg):
            return
        if self._consume_input():
            return
        self._vm.bridge_stop_providers.clear()
        self._start_session_send(ProviderName.GEMINI, cfg)

    def send_to_ollama(self) -> None:
        if not self._require_idle():
            return
        cfg = self._gather_config()
        if not self._validate_provider(ProviderName.OLLAMA, cfg):
            return
        if self._consume_input():
            return
        self._vm.bridge_stop_providers.clear()
        self._start_session_send(ProviderName.OLLAMA, cfg)

    def _available_participants(self, cfg: ProgramSettings) -> list[ProviderName]:
        participants = [
            provider
            for provider in ProviderName
            if cfg.key_for(provider) and provider.value in cfg.enabled_providers
        ]
        return participants or [cfg.starter_provider]

    def bridge_step(self) -> None:
        if not self._require_idle():
            return
        cfg = self._gather_config()
        if self._vm.orchestrator.turn_policy == TurnPolicy.SINGLE:
            messagebox.showinfo(
                "Single Turn Policy",
                "Turn policy is set to Single — use the individual provider buttons.",
            )
            return
        if self._consume_input():
            return
        participants = self._available_participants(cfg)
        if cfg.starter_provider not in participants:
            messagebox.showwarning(
                "Starter Not Enabled",
                f"Starter provider {cfg.starter_provider.value} is not enabled. Enable it or change the starter.",
            )
            return
        provider = self._svc.next_bridge_provider(cfg.starter_provider, participants)
        if not self._validate_provider(provider, cfg):
            return
        self._start_session_send(provider, cfg)

    def bridge_auto(self) -> None:
        """Start autonomous multi-provider Bridge Auto via WorkerSession.

        D131: Uses WorkerSession as the sole execution spine with
        deterministic provider rotation.  LoopEngine is deprecated.
        """
        if not self._require_idle():
            return
        cfg = self._gather_config()
        if self._vm.orchestrator.turn_policy == TurnPolicy.SINGLE:
            messagebox.showinfo(
                "Single Turn Policy",
                "Turn policy is set to Single — use the individual provider buttons.",
            )
            return
        if self._consume_input():
            return
        participants = self._available_participants(cfg)
        if cfg.starter_provider not in participants:
            messagebox.showwarning(
                "Starter Not Enabled",
                f"Starter provider {cfg.starter_provider.value} is not enabled. Enable it or change the starter.",
            )
            return

        for provider in participants:
            if not self._validate_provider(provider, cfg):
                return

        # Build deterministic rotation order
        ordered_participants: list[str] = []
        for p_name in cfg.participant_order:
            try:
                p_enum = ProviderName(p_name)
                if p_enum in participants:
                    ordered_participants.append(p_enum.value)
            except ValueError:
                pass

        for p_enum in participants:
            if p_enum.value not in ordered_participants:
                ordered_participants.append(p_enum.value)

        participant_order = tuple(ordered_participants)
        max_turns = self._read_view_input().auto_turns

        chunk = WorkChunk(
            chunk_id=_uuid.uuid4().hex[:12],
            parent_job_id="bridge-auto",
            title="Bridge Auto",
            objective=cfg.objective,
            context="",
        )

        profile = MissionProfile(
            profile_id=_uuid.uuid4().hex[:12],
            goal=cfg.objective,
            provider=cfg.starter_provider.value,
            model=cfg.model_for(cfg.starter_provider),
            system_prompt=cfg.system_prompt_for(cfg.starter_provider),
            operator_seed_instructions="",
            autonomous=True,
            multi_turn=False,  # autonomous handles its own loop
            max_auto_turns=max_turns,
            provider_rotation=participant_order,
            settings={
                "max_output_tokens": cfg.max_output_tokens,
                "context_turns": cfg.context_turns,
                "stream": cfg.stream,
            },
        )

        # Executor factory: creates a ProviderTurnAdapter for any provider
        # Captures cfg snapshot at construction time (frozen config discipline)
        cfg_snapshot = cfg

        def _make_executor(provider_name_str: str) -> ProviderTurnAdapter:
            pn = ProviderName(provider_name_str)
            return ProviderTurnAdapter(
                provider_name=pn,
                api_key=cfg_snapshot.key_for(pn),
                model_id=cfg_snapshot.model_for(pn),
                provider_config=cfg_snapshot.pcfg_for(pn),
                max_output_tokens=cfg_snapshot.max_output_tokens,
                context_turns=cfg_snapshot.context_turns,
                stream=cfg_snapshot.stream,
                cell_ids=tuple(cfg_snapshot.active_memory_cells),
            )

        session = WorkerSession(
            chunk, profile,
            executor_factory=_make_executor,
        )

        self._set_run_state(AppRunState.BRIDGE_RUNNING)
        self._active_session = session
        self._last_run_mode = "bridge_auto"
        self._vm.start_auto_bridge(max_turns)
        self._set_status("Bridge Auto running…")
        self.last_metrics_var.set("turn: —")

        session.start()
        self._poll_active_session()

        log.info(
            "Bridge Auto started: session_id=%s participants=%s max_turns=%d",
            session.session_id, participant_order, max_turns,
        )

    def stop_auto(self) -> None:
        """Stop current execution — handles both WorkerSession and legacy LoopEngine paths."""
        if self._active_session is not None:
            self._active_session.cancel_and_discard()
            # _finish_session_send will be called by _poll_active_session
        if self._loop_engine is not None:
            self._loop_engine.request_stop()
        self._vm.on_stop_requested()
        self._svc.stop()
        self._set_status(self._vm.status)

    # ── Worker Session launch (D125, updated D126) ────────────────────────

    def _launch_worker_session(self) -> None:
        """Launch a WorkerSession-owned execution via the Run menu.

        Constructs a WorkChunk, MissionProfile, and ProviderTurnAdapter
        from the current config, then creates a WorkerSession with the
        real executor and opens a WorkerWindow bound to it.

        The parent retains no execution lifecycle ownership — the session
        owns the provider turn entirely.  The session is tracked in the
        worker registry and cleaned up via explicit on_complete callback.
        """
        cfg = self._gather_config()

        # Determine the provider to use — starter provider from config
        provider = cfg.starter_provider
        if not self._validate_provider(provider, cfg):
            return

        # Prompt the operator for an objective/instruction
        objective = simpledialog.askstring(
            "Worker Session",
            "Objective for this worker session:",
            initialvalue=cfg.objective,
            parent=self,
        )
        if not objective:
            return  # cancelled

        chunk = WorkChunk(
            chunk_id=_uuid.uuid4().hex[:12],
            parent_job_id=_uuid.uuid4().hex[:8],
            title=f"Worker: {provider.value}",
            objective=objective,
            context="",
        )

        profile = MissionProfile(
            profile_id=_uuid.uuid4().hex[:12],
            goal=objective,
            provider=provider.value,
            model=cfg.model_for(provider),
            system_prompt=cfg.system_prompt_for(provider),
            operator_seed_instructions="",
            multi_turn=True,  # windowed sessions support multi-turn discourse
            plugins=tuple(cfg.active_plugins),
            settings={
                "max_output_tokens": cfg.max_output_tokens,
                "context_turns": cfg.context_turns,
                "stream": cfg.stream,
            },
        )

        adapter = ProviderTurnAdapter(
            provider_name=provider,
            api_key=cfg.key_for(provider),
            model_id=cfg.model_for(provider),
            provider_config=cfg.pcfg_for(provider),
            max_output_tokens=cfg.max_output_tokens,
            context_turns=cfg.context_turns,
            stream=cfg.stream,
            cell_ids=tuple(cfg.active_memory_cells),
        )

        session = WorkerSession(chunk, profile, executor=adapter)
        session.start()

        # Explicit callbacks — no master introspection (D126/D128)
        window = WorkerWindow(
            self, session, chunk, profile,
            on_complete=self._on_worker_complete,
            on_cancel=self._on_worker_cancel,
            on_send_to_main=self._on_worker_send_to_main,
        )
        self._register_worker(session, window=window)
        log.info(
            "Worker session launched: session_id=%s provider=%s model=%s chunk_id=%s",
            session.session_id, provider.value, cfg.model_for(provider), chunk.chunk_id,
        )
        self._set_status(f"Worker session active: {session.session_id}")

    def _engine_cancel_requested(self) -> bool:
        return self._vm.stop_requested

    def _on_engine_turn_start(self, provider: str, turn_number: int) -> None:
        with contextlib.suppress(ValueError):
            self._vm.begin_request(ProviderName(provider))
        self._set_engine_state("running")
        self._sync_stop_button()
        self._set_status(f"Turn {turn_number}: {provider}…")

    def _on_engine_turn_complete(self, provider: str, turn_number: int) -> None:
        _ = provider
        _ = turn_number
        self._engine_clear_streaming_preview()
        self._render_transcript()
        self._sync_stop_button()

    def _on_engine_turn_stream(self, provider: str, turn_number: int, chunk: str) -> None:
        turn_key = (provider, turn_number)
        if self._engine_stream_turn != turn_key:
            # New turn detected — open a fresh pending stream.
            self._engine_stream_turn = turn_key
            self._engine_stream_header_open = True
            try:
                prov = ProviderName(provider)
            except ValueError:
                prov = ProviderName.OPENAI
            self._transcript_mgr.begin_stream(prov)
        self._transcript_mgr.append_chunk(chunk)
        self._render_active_tail()

    def _engine_clear_streaming_preview(self) -> None:
        self._engine_stream_turn = None
        self._engine_stream_header_open = False

    def _on_engine_turn_metrics(self, metrics: TurnMetrics) -> None:
        if metrics.token_count is not None:
            self._vm.total_tokens += metrics.token_count
        self._vm.request_in_flight = False
        self._vm.last_provider = ProviderName(metrics.provider) if metrics.provider in ProviderName._value2member_map_ else None
        if metrics.success:
            status = f"✓ {metrics.provider} — {metrics.token_count or 0} tokens"
        elif metrics.stop_reason == StopReason.MANUAL_HALT.value:
            status = f"Stop requested during {metrics.provider} turn."
        elif metrics.error_message:
            status = f"{metrics.provider} error: {metrics.error_message}"
        else:
            status = f"{metrics.provider} turn failed."
        token_text = "? tok" if metrics.token_count is None else f"{metrics.token_count} tok"
        outcome = "ok" if metrics.success else "fail"
        retry_text = "" if metrics.retry_count == 0 else f" · retry {metrics.retry_count}"
        model_id = metrics.model_id
        if model_id is None and metrics.provider in ProviderName._value2member_map_:
            model_id = self._gather_config().model_for(ProviderName(metrics.provider))
        turn_cost = 0.0
        if metrics.success and model_id and metrics.provider in ProviderName._value2member_map_:
            turn_cost = self._apply_cost_metrics(ProviderName(metrics.provider), model_id, metrics)
        cost_text = f"${turn_cost:.4f}" if metrics.success else "cost ?"
        self.last_metrics_var.set(
            f"turn {metrics.turn_number} {metrics.provider} {outcome}{retry_text} · {metrics.latency_ms} ms · {token_text} · {cost_text}"
        )
        self._update_token_label()
        self._sync_stop_button()
        self._set_status(status)

    def _on_engine_halted(self, reason: StopReason) -> None:
        self._loop_engine = None
        self._engine_clear_streaming_preview()
        self._vm.request_in_flight = False
        self._vm.auto_running = False
        self._vm.auto_remaining = 0
        self._vm.stop_requested = reason == StopReason.MANUAL_HALT
        self._set_run_state(AppRunState.IDLE)
        self._render_transcript()
        self._set_status(f"Run complete: {reason.value}")

    def clear_transcript(self) -> None:
        if self._svc.busy:
            messagebox.showinfo("Busy", "Wait for current request to finish.")
            return
        self._svc.clear_transcript()
        self._vm.on_transcript_cleared()
        self._restore_cost_state()
        self._persist_session_usage()
        self._update_token_label()
        self._refresh_cost_dashboard()
        self._render_transcript(full_rebuild=True)
        self._set_status(self._vm.status)

    # ─────────────────────────── memory-cell pack helpers ────────────────────

    def _get_active_pack_id(self) -> str | None:
        """Map selected pack display name back to pack_id."""
        name = self.active_pack_var.get()
        for pack in list_cell_packs():
            if pack.name == name:
                return pack.pack_id
        return None

    def _on_pack_selected(self, _event: object = None) -> None:
        """Called when operator selects a pack in the combobox."""
        pack_id = self._get_active_pack_id()
        if pack_id:
            self._vm.apply_pack(pack_id)
            if self._svc.session_id:
                self._store.update_session_pack_id(self._svc.session_id, pack_id)
        self._update_pack_label()

    def _update_pack_label(self) -> None:
        """Update the description label under the pack selector."""
        if not hasattr(self, "_pack_label"):
            return
        pack_id = self._get_active_pack_id()
        if pack_id:
            pack = get_cell_pack(pack_id)
            desc = pack.description if pack else ""
            cells = len(pack) if pack else 0
            self._pack_label.config(text=f"{desc}  ({cells} cells)")
        else:
            self._pack_label.config(text="Custom cell selection")

    def _selected_turn_policy(self) -> TurnPolicy | None:
        with contextlib.suppress(ValueError):
            return TurnPolicy(self.turn_policy_var.get())
        return None

    def _on_policy_selected(self, _event: object = None) -> None:
        """Called when operator selects a turn policy in the combobox."""
        policy = self._selected_turn_policy()
        if policy is not None:
            self._vm.set_turn_policy(policy)
        self._sync_policy_description()
        self._sync_policy_controls()

    def _sync_policy_description(self) -> None:
        """Update the description label under the turn policy selector."""
        if not hasattr(self, "_policy_desc_var"):
            return
        policy = self._selected_turn_policy()
        self._policy_desc_var.set(TURN_POLICY_DESCRIPTIONS.get(policy, "") if policy else "")

    def _sync_policy_controls(self) -> None:
        if not hasattr(self, "bridge_step_btn") or not hasattr(self, "bridge_auto_btn"):
            return
        policy = self._selected_turn_policy()
        bridge_state = tk.DISABLED if policy == TurnPolicy.SINGLE else tk.NORMAL
        self.bridge_step_btn.config(state=bridge_state)
        self.bridge_auto_btn.config(state=bridge_state)

    def _rebuild_compiled_preview(self) -> None:
        """Refresh compiled prompt in the preview window if it is open."""
        # Preview is opened on demand via button — nothing to do here unless open


    def _open_dod_overlay(self) -> None:
        """Open modal Conversation Setup / DoD overlay.

        Strict Draft Pattern: all edits happen in local text widgets and a
        local pack var.  Nothing is written to authoritative parent state
        until Apply/Done calls _apply_and_save_new_config().
        Cancel/close destroys the overlay without mutation.
        """
        overlay = tk.Toplevel(self)
        overlay.title("Conversation Setup — Definition of Done")
        overlay.transient(self)
        # Preferred 1200x850, min 900x650, clamped to screen
        _PREF_W, _PREF_H, _MIN_W, _MIN_H, _MARGIN = 1200, 850, 900, 650, 40
        _sw = self.winfo_screenwidth()
        _sh = self.winfo_screenheight()
        _cap_w = _sw - 2 * _MARGIN
        _cap_h = _sh - 2 * _MARGIN
        _ow = min(max(_MIN_W, _PREF_W), _cap_w)
        _oh = min(max(_MIN_H, _PREF_H), _cap_h)
        overlay.geometry(f"{_ow}x{_oh}")
        overlay.minsize(_MIN_W, _MIN_H)
        # Center on parent
        overlay.update_idletasks()
        px = self.winfo_x() + (self.winfo_width() - _ow) // 2
        py = self.winfo_y() + (self.winfo_height() - _oh) // 2
        overlay.geometry(f"+{max(0, px)}+{max(0, py)}")
        overlay.grab_set()

        # Local draft var for memory pack (not bound to parent)
        draft_pack_var = tk.StringVar(value=self.active_pack_var.get())

        nb = ttk.Notebook(overlay)
        nb.pack(fill="both", expand=True, padx=8, pady=(8, 0))

        # --- Tab 1: Session Goal / DoD ---
        goal_frame = ttk.Frame(nb, padding=8)
        nb.add(goal_frame, text="Session Goal")
        goal_frame.columnconfigure(0, weight=1)
        goal_frame.rowconfigure(1, weight=1)
        ttk.Label(goal_frame, text="Definition of Done / Objective:",
                  style="Heading.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 4))
        goal_text = scrolledtext.ScrolledText(goal_frame, wrap=tk.WORD, height=8)
        goal_text.grid(row=1, column=0, sticky="nsew")
        goal_text.insert("1.0", self.objective_var.get())

        # --- Tab 2: Base Prompts ---
        prompts_frame = ttk.Frame(nb, padding=8)
        nb.add(prompts_frame, text="Base Prompts")
        prompt_nb = ttk.Notebook(prompts_frame)
        prompt_nb.pack(fill="both", expand=True)
        prompt_widgets: dict[str, scrolledtext.ScrolledText] = {}
        for prov_label, attr in (
            ("OpenAI", "_base_prompt_openai"),
            ("Anthropic", "_base_prompt_anthropic"),
            ("Gemini", "_base_prompt_gemini"),
            ("Ollama", "_base_prompt_ollama"),
        ):
            pf = ttk.Frame(prompt_nb, padding=4)
            prompt_nb.add(pf, text=prov_label)
            pf.columnconfigure(0, weight=1)
            pf.rowconfigure(0, weight=1)
            tw = scrolledtext.ScrolledText(pf, wrap=tk.WORD)
            tw.grid(row=0, column=0, sticky="nsew")
            tw.insert("1.0", getattr(self, attr, ""))
            prompt_widgets[attr] = tw

        # --- Tab 3: Provider Order ---
        order_frame = ttk.Frame(nb, padding=8)
        nb.add(order_frame, text="Provider Order")
        order_frame.columnconfigure(0, weight=1)
        order_frame.rowconfigure(0, weight=1)
        order_lb = tk.Listbox(order_frame, height=6, font=("Consolas", 10))
        order_lb.grid(row=0, column=0, sticky="nsew")
        current_order = list(getattr(self._vm.config, "participant_order",
                                     ["openai", "anthropic", "gemini", "ollama"]))
        for item in current_order:
            order_lb.insert(tk.END, item)
        btn_frame = ttk.Frame(order_frame)
        btn_frame.grid(row=0, column=1, sticky="ns", padx=(4, 0))
        def _move_up() -> None:
            sel = order_lb.curselection()
            if not sel or sel[0] == 0:
                return
            idx = sel[0]
            val = order_lb.get(idx)
            order_lb.delete(idx)
            order_lb.insert(idx - 1, val)
            order_lb.selection_set(idx - 1)
        def _move_down() -> None:
            sel = order_lb.curselection()
            if not sel or sel[0] >= order_lb.size() - 1:
                return
            idx = sel[0]
            val = order_lb.get(idx)
            order_lb.delete(idx)
            order_lb.insert(idx + 1, val)
            order_lb.selection_set(idx + 1)
        ttk.Button(btn_frame, text="▲ Up", command=_move_up).pack(pady=2)
        ttk.Button(btn_frame, text="▼ Down", command=_move_down).pack(pady=2)

        # --- Tab 4: Memory Cells (local draft var) ---
        cell_frame = ttk.Frame(nb, padding=8)
        nb.add(cell_frame, text="Memory Pack")
        ttk.Label(cell_frame, text="Active Pack:").pack(anchor="w", pady=(0, 4))
        pack_combo = ttk.Combobox(cell_frame, textvariable=draft_pack_var,
                                  state="readonly", width=30)
        pack_names = [p.name for p in self._vm.available_packs()]
        pack_combo["values"] = pack_names
        pack_combo.pack(anchor="w")

        # --- Footer ---
        footer = ttk.Frame(overlay)
        footer.pack(fill="x", padx=8, pady=8)

        def _apply() -> None:
            # Transfer draft state → parent in one step
            self.objective_var.set(goal_text.get("1.0", tk.END).strip())
            for attr, tw in prompt_widgets.items():
                setattr(self, attr, tw.get("1.0", tk.END).strip())
            self.active_pack_var.set(draft_pack_var.get())
            new_order = [str(order_lb.get(i)) for i in range(order_lb.size())]
            # Build config and hand off through single parent path
            cfg = self._gather_config()
            cfg = replace(cfg, participant_order=tuple(new_order))
            self._apply_and_save_new_config(cfg)

        def _done() -> None:
            _apply()
            overlay.grab_release()
            overlay.destroy()

        def _cancel() -> None:
            overlay.grab_release()
            overlay.destroy()

        ttk.Button(footer, text="Apply", command=_apply).pack(side="left", padx=4)
        ttk.Button(footer, text="Done", command=_done).pack(side="left", padx=4)
        ttk.Button(footer, text="Cancel", command=_cancel).pack(side="right", padx=4)

        overlay.protocol("WM_DELETE_WINDOW", _cancel)

    def _open_settings(self) -> None:
        """Launch the Settings & Base Prompts dialog."""
        SettingsDialog(self)

    def _refresh_model_catalog(self) -> None:
        """Refresh model lists from live APIs in background threads."""
        cfg = self._gather_config()
        # Capture current selections BEFORE any mutation
        saved_selections: dict[str, str] = {
            ProviderName.OPENAI.value: self.openai_model_var.get(),
            ProviderName.ANTHROPIC.value: self.anthropic_model_var.get(),
            ProviderName.GEMINI.value: self.gemini_model_var.get(),
            ProviderName.OLLAMA.value: self.ollama_model_var.get(),
        }
        keys: dict[str, str] = {
            ProviderName.OPENAI.value: cfg.openai_key.get_secret(),
            ProviderName.ANTHROPIC.value: cfg.anthropic_key.get_secret(),
            ProviderName.GEMINI.value: cfg.gemini_key.get_secret(),
            ProviderName.OLLAMA.value: cfg.ollama_endpoint,
        }
        self._set_status("Refreshing model catalog…")

        def _fetch_and_apply() -> None:
            results: dict[str, CatalogResult] = {}
            for provider in ProviderName:
                key = keys.get(provider.value, "")
                if key:
                    result = self._catalog.get_models(provider, api_key=key, force_refresh=True)
                else:
                    result = self._catalog.get_models(provider)
                results[provider.value] = result
            # Apply results back on the main thread
            self.after(0, lambda: self._apply_catalog_results(results, saved_selections))

        threading.Thread(target=_fetch_and_apply, daemon=True, name="model-catalog-refresh").start()

    def _apply_catalog_results(
        self,
        results: dict[str, CatalogResult],
        saved_selections: dict[str, str],
    ) -> None:
        """Apply fetched model lists to comboboxes, preserving selections."""
        updated_count = 0
        for prov_val, result in results.items():
            provider = ProviderName(prov_val)
            self._apply_single_catalog_result(
                provider,
                result,
                saved_selections.get(prov_val, ""),
            )
            if self._model_combos.get(provider.value) is not None:
                updated_count += 1
        total = sum(len(r.models) for r in results.values())
        if updated_count > 0:
            self._set_status(f"Model catalog refreshed ({total} models).")
        else:
            self._set_status(
                f"Model catalog cached ({total} models). "
                f"Open Settings to see updated models."
            )

    def _apply_single_catalog_result(
        self,
        provider: ProviderName,
        result: CatalogResult,
        previous_selection: str,
    ) -> None:
        """Apply a single provider's catalog result to the main-window controls."""
        combo = self._model_combos.get(provider.value)
        src_lbl = self._model_source_labels.get(provider.value)
        if combo is None:
            # Combos only exist while SettingsDialog is open.
            # The cache was already updated by the background fetch —
            # next dialog open will pick up the refreshed models.
            log.debug(
                "Catalog result for %s cached (%d models [%s]) but "
                "no combobox to update — Settings dialog not open",
                provider.value, len(result.models), result.source.value,
            )
            return
        model_var = self._model_var_for(provider)
        model_var.set(previous_selection)
        self._populate_model_combo(provider, result, combo, model_var)
        if src_lbl is not None:
            label = f"[{result.source.value}]"
            if result.fetched_at:
                label = f"{label} {result.fetched_at}"
            src_lbl.config(text=label)
        id_to_display = self._model_id_to_display.get(provider.value, {})
        if previous_selection in id_to_display:
            combo.set(id_to_display[previous_selection])
        elif previous_selection:
            combo.set(previous_selection)
        self._refresh_model_capability_state(provider)

    def export_profile_no_secrets(self) -> None:
        """Export current config as JSON with API keys stripped."""
        cfg = self._gather_config()
        profile = settings_to_storable_dict(cfg)
        # Strip secrets — replace key values with empty strings
        for key_field in ("openai_key", "anthropic_key", "gemini_key"):
            profile[key_field] = ""

        target = filedialog.asksaveasfilename(
            title="Export Profile (No Secrets)",
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
            initialfile="atticus_profile.json",
        )
        if not target:
            return
        Path(target).write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
        self._set_status(f"Profile exported → {target} (no secrets)")

    def import_profile(self) -> None:
        """Import a JSON profile, preserving current API keys when imported keys are empty."""
        target = filedialog.askopenfilename(
            title="Import Profile",
            filetypes=[("JSON Profile", "*.json"), ("All files", "*.*")],
        )
        if not target:
            return
        try:
            raw_loaded = json.loads(Path(target).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            messagebox.showerror("Import Failed", f"Could not read profile:\n{exc}")
            return
        if not isinstance(raw_loaded, dict):
            messagebox.showerror("Import Failed", "Profile must be a JSON object.")
            return

        raw: dict[str, object] = dict(raw_loaded)
        current_cfg = self._gather_config()
        for key_field, current_key in (
            ("openai_key", current_cfg.openai_key.get_secret()),
            ("anthropic_key", current_cfg.anthropic_key.get_secret()),
            ("gemini_key", current_cfg.gemini_key.get_secret()),
        ):
            if not raw.get(key_field):
                raw[key_field] = current_key

        imported_cfg = settings_from_dict(raw)
        self._apply_config(imported_cfg)
        self._set_status(f"Profile imported ← {Path(target).name}")

    def _sync_objective_from_text(self, _event: object = None) -> None:
        """Sync objective text widget → objective_var on key release."""
        text = self._objective_text.get("1.0", "end-1c").strip()
        self.objective_var.set(text)

    def _clear_input(self) -> None:
        """Clear only the input text box."""
        self.input_text.delete("1.0", tk.END)
        self._set_status("Input cleared.")

    def _clear_transcript_view(self) -> None:
        """Visually clear the transcript pane without deleting DB data."""
        self.transcript_text.config(state=tk.NORMAL)
        self.transcript_text.delete("1.0", tk.END)
        self.transcript_text.config(state=tk.DISABLED)
        self._set_status("Transcript view cleared (DB preserved).")

    def _wipe_current_session(self) -> None:
        """Permanently delete the current session and all turns from the SQLite DB."""
        if not self._svc.session_id:
            messagebox.showinfo("No Session", "No active session to delete.", parent=self)
            return

        proceed = messagebox.askyesno(
            "Delete Session",
            "Permanently delete this session and all its turns from the database?\n\n"
            "This cannot be undone.",
            parent=self,
        )
        if not proceed:
            return

        self._store.delete_session(self._svc.session_id)
        self._svc.clear_transcript()
        self._vm.on_transcript_cleared()
        if hasattr(self, "_cost_service"):
            self._cost_service.reset()
        self._refresh_cost_dashboard()
        self.input_text.delete("1.0", tk.END)
        self._render_transcript(full_rebuild=True)
        self._refresh_session_list()
        self._set_status("Session permanently deleted.")

    def _attach_file(self) -> None:
        target = filedialog.askopenfilename(
            title="Attach File or Archive",
            filetypes=[("Text, Markdown & Zip", "*.txt *.md *.zip"), ("All Files", "*.*")],
            parent=self,
        )
        if not target:
            return

        path = Path(target)
        files_to_read: list[Path] = []

        if path.suffix.lower() == ".zip":
            from core.file_utils import safe_extract_zip
            from persistence.path_migration import ensure_atticus_dir

            ensure_atticus_dir()
            workspace_dir = Path.home() / ".atticus" / "workspace" / path.stem
            try:
                extracted = safe_extract_zip(path, workspace_dir)
                allowed_exts = {".txt", ".md", ".py", ".json", ".csv", ".yml", ".yaml", ".ini"}
                files_to_read = [f for f in extracted if f.suffix.lower() in allowed_exts]
            except OSError as exc:
                messagebox.showerror("Zip Error", f"Could not extract zip:\n{exc}", parent=self)
                return
        else:
            files_to_read = [path]

        if not files_to_read:
            messagebox.showinfo("No Files", "No valid text files found to attach.", parent=self)
            return

        combined_content: list[str] = []
        total_chars = 0

        for f in files_to_read:
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
                combined_content.append(
                    f"\n\n--- File: {f.name} ---\n{content}\n-------------------------\n"
                )
                total_chars += len(content)
            except OSError as exc:
                combined_content.append(
                    f"\n\n--- File: {f.name} (ERROR READING: {exc}) ---\n"
                )

        final_text = "".join(combined_content)
        est_tokens = total_chars // 4

        if est_tokens > 8000:
            proceed = messagebox.askyesno(
                "Large Payload Warning",
                f"These files total approximately {est_tokens:,} tokens.\n\n"
                "Attaching this much text may consume significant context limits and slow down the UI.\n\n"
                "Do you want to proceed?",
                parent=self,
            )
            if not proceed:
                return

        self.input_text.config(state=tk.NORMAL)
        self.input_text.insert(tk.END, final_text)
        self.input_text.see(tk.END)
        self._set_status(f"Attached {len(files_to_read)} file(s) (~{est_tokens:,} tokens)")

    def save_current_config(self) -> None:
        cfg = self._gather_config()
        # B5: Commit through SettingsController for authoritative persistence
        self._settings_ctrl.commit_draft(cfg)
        try:
            import warnings
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", InsecureStorageWarning)
                path = self._settings_ctrl.save()
            if caught:
                messagebox.showwarning(
                    "Insecure Storage",
                    "API keys were saved to plaintext config file because "
                    "ATTICUS_INSECURE_PLAINTEXT=1 is set.\n\n"
                    "This is insecure. Use OS keyring or environment variables instead.",
                )
        except SecretStorageUnavailableError as exc:
            messagebox.showwarning(
                "Keys Not Saved",
                f"{exc.message}\n\nYour other settings have been saved.",
            )
            self._set_status("⚠ Settings saved — API keys not persisted (no secure storage)")
            return
        if self._svc.session_id:
            self._store.update_session_objective(self._svc.session_id, cfg.objective)
        status_info = key_storage_status()
        self._set_status(f"Config saved → {path}  [{status_info['source']}]")

    def _copy_transcript_markdown(self) -> None:
        """Copy the current transcript as Markdown to the system clipboard."""
        turns = self._svc.get_transcript()
        if not turns:
            self._set_status("Nothing to copy — transcript is empty.")
            return
        cfg = self._gather_config()
        md = self._transcript_export.to_markdown(turns, objective=cfg.objective)
        self.clipboard_clear()
        self.clipboard_append(md)
        self._set_status(f"Transcript copied to clipboard ({len(turns)} turns).")

    # ─────────────────────────── TTS UI helpers ───────────────────────────

    def _show_transcript_context_menu(self, event: tk.Event) -> None:
        """Show the transcript right-click context menu."""
        try:
            self._transcript_context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._transcript_context_menu.grab_release()

    def _copy_transcript_selection(self) -> None:
        """Backward-compatible alias for full transcript markdown copy."""
        self._copy_transcript_markdown()

    def _get_last_provider_turn_text(self) -> str | None:
        """Return the text of the last provider (assistant) turn, or None."""
        turns = self._svc.get_transcript()
        for turn in reversed(turns):
            if turn.speaker in (Speaker.OPENAI, Speaker.ANTHROPIC, Speaker.GEMINI, Speaker.OLLAMA):
                text = turn.text.strip()
                if text:
                    return text
        return None

    def _speak_transcript_selection(self) -> None:
        """Speak the transcript text after visibly highlighting what will be read."""
        selected = self._select_all_transcript_text()
        if not selected:
            self._set_status("No text selected.")
            return
        self._dispatch_tts_text(selected)

    def _speak_last_turn(self) -> None:
        """Speak the last provider turn(s) based on the most recent run mode."""
        count = 3 if self._last_run_mode == "bridge_auto" else 1
        ranges = self._get_last_provider_turn_ranges(count)
        text = self._set_transcript_highlight(ranges)
        if text:
            self._dispatch_tts_text(text)
        else:
            self._set_status("No provider turn to speak.")

    def _set_transcript_highlight(self, ranges: list[TranscriptTurnRange]) -> str:
        self.transcript_text.config(state=tk.NORMAL)
        self.transcript_text.tag_remove("tts_highlight", "1.0", tk.END)
        for r in ranges:
            tag_ranges = self.transcript_text.tag_ranges(r.tag_name)
            if tag_ranges:
                self.transcript_text.tag_add("tts_highlight", tag_ranges[0], tag_ranges[1])
        if ranges:
            tag_ranges = self.transcript_text.tag_ranges(ranges[0].tag_name)
            if tag_ranges:
                self.transcript_text.see(tag_ranges[0])
        self.transcript_text.config(state=tk.DISABLED)
        return "\n\n".join(r.speak_text for r in ranges if r.speak_text)

    def _select_all_transcript_text(self) -> str:
        if not self._transcript_turn_ranges:
            return ""
        self.transcript_text.config(state=tk.NORMAL)
        self.transcript_text.tag_remove("tts_highlight", "1.0", tk.END)
        self.transcript_text.tag_add("tts_highlight", "1.0", "end-1c")
        self.transcript_text.config(state=tk.DISABLED)
        return self.transcript_text.get("1.0", "end-1c")

    def _get_last_provider_turn_ranges(self, count: int) -> list[TranscriptTurnRange]:
        provider_ranges = [
            rng for rng in self._transcript_turn_ranges
            if rng.speaker in (Speaker.OPENAI, Speaker.ANTHROPIC, Speaker.GEMINI, Speaker.OLLAMA) and rng.speak_text
        ]
        if count <= 0:
            return []
        return provider_ranges[-count:]

    def _queue_tts_event(self, event: TTSEvent) -> None:
        try:
            self.after(0, self._on_tts_event, event)
        except tk.TclError:
            return

    def _on_tts_event(self, event: TTSEvent) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if event.spend_estimate is not None:
            self._apply_tts_spend_estimate(event.spend_estimate)
        status_map = {
            "queued": event.message or "Audio queued…",
            "synthesizing": "Synthesizing speech…",
            "playing": "Speaking…",
            "completed": "Audio complete.",
            "stopped": "Audio stopped.",
            "failed_synthesis": event.message or "Speech synthesis failed.",
            "failed_playback": event.message or "Playback failed.",
        }
        self._set_status(status_map.get(event.status, "TTS update"))

    def _apply_tts_spend_estimate(self, estimate: TTSSpendEstimate) -> None:
        self._cost_service.add_tts_estimate(estimate)
        self._vm.total_tts_cost_usd = self._cost_service.total_tts_cost_usd
        self._vm.total_tts_input_tokens = self._cost_service.total_tts_input_tokens
        self._vm.total_cost_usd = self._cost_service.grand_total_cost_usd
        self._persist_session_usage()
        self._refresh_cost_dashboard()

    def _stop_tts(self) -> None:
        """Stop any in-progress TTS playback."""
        if self._tts_service is not None:
            self._tts_service.stop()

    def _dispatch_tts_text(self, text: str) -> None:
        """Send text to the TTS service for background playback.

        All Tk widget reads must happen before calling this method.
        This method only touches the TTS service (which is internally threaded).
        """
        if not text or not text.strip():
            return
        if self._tts_service is None or not self._tts_service.is_available:
            self._set_status("TTS service not available.")
            return
        self._tts_service.speak_text(text)

    def export_md(self) -> None:
        turns = self._svc.get_transcript()
        if not turns:
            messagebox.showinfo("Empty", "Nothing to export.")
            return
        target = filedialog.asksaveasfilename(
            title="Export Markdown",
            defaultextension=".md",
            filetypes=[("Markdown", "*.md")],
            initialfile="transcript.md",
        )
        if not target:
            return
        cfg = self._gather_config()
        session_name = ""
        if self._svc.session_id:
            session_info = self._store.get_session(self._svc.session_id)
            session_name = session_info.name if session_info else ""
        self._store.export_markdown(Path(target), turns, cfg.objective, session_name)
        self._set_status(f"Exported → {target}")

    def export_jsonl(self) -> None:
        turns = self._svc.get_transcript()
        if not turns:
            messagebox.showinfo("Empty", "Nothing to export.")
            return
        target = filedialog.asksaveasfilename(
            title="Export JSONL",
            defaultextension=".jsonl",
            filetypes=[("JSONL", "*.jsonl")],
            initialfile="transcript.jsonl",
        )
        if not target:
            return
        self._store.export_jsonl(Path(target), turns)
        self._set_status(f"Exported → {target}")

    def _run_active_plugins(self) -> None:
        if self._svc.busy:
            messagebox.showinfo("Busy", "Wait for current request to finish.")
            return
        cfg = self._gather_config()
        if not cfg.active_plugins:
            messagebox.showinfo("No plugins", "Enable at least one plugin.")
            return
        result_turns = self._svc.run_plugins(cfg.active_plugins, code_runner_enabled=cfg.code_runner_enabled)
        self._render_transcript()
        self._set_status(f"Ran {len(result_turns)} plugin(s).")

    def preview_compiled_prompts(self) -> None:
        cfg = self._gather_config()
        # Sync viewmodel before preview
        self._vm.apply_config(cfg)
        self._vm.recompile_prompts()

        win = tk.Toplevel(self)
        win.title("Atticus — Compiled Prompt Preview")
        win.geometry("1100x720")

        # Header: active pack name + cell count
        hdr = ttk.Frame(win, padding=(8, 6, 8, 0))
        hdr.pack(fill="x")
        pack_name = self._vm.active_pack_name()
        cell_count = len(cfg.active_memory_cells)
        ttk.Label(
            hdr,
            text=f"Active pack: {pack_name}   |   {cell_count} selected cells   |   {len(list(ProviderName))} provider prompts",
            font=("", 9, "bold"),
        ).pack(side="left")

        notebook = ttk.Notebook(win)
        notebook.pack(fill="both", expand=True, padx=8, pady=6)

        for provider in ProviderName:
            frame = ttk.Frame(notebook, padding=8)
            notebook.add(frame, text=provider.value.upper())
            compiled = compile_system_prompt(
                provider=provider,
                base_system_prompt=cfg.system_prompt_for(provider),
                objective=cfg.objective,
                selected_cell_ids=cfg.active_memory_cells,
            )
            # Meta row: cell ids and layer count
            meta_text = (
                f"Cells active: {', '.join(compiled.active_cell_ids) or 'none'}   |   "
                f"Layers: {len(compiled.layers)}   |   "
                f"Chars: {len(compiled.system_prompt):,}"
            )
            ttk.Label(frame, text=meta_text, anchor="w", foreground="#555", font=("", 8)).pack(fill="x")

            # Layer breakdown (collapsible-style label)
            layer_names = "  →  ".join(f"[{lyr.title}]" for lyr in compiled.layers)
            ttk.Label(
                frame, text=f"Order: {layer_names}", anchor="w",
                foreground="#888", font=("", 7), wraplength=1000,
            ).pack(fill="x", pady=(2, 4))

            box = scrolledtext.ScrolledText(frame, wrap=tk.WORD)
            box.pack(fill="both", expand=True, pady=(6, 0))
            box.insert("1.0", compiled.system_prompt)
            box.config(state=tk.DISABLED)

    def _start_turn(self, provider: ProviderName, cfg: ProgramSettings) -> None:
        self._vm.begin_request(provider)
        self._sync_stop_button()
        self._set_status(self._vm.status)
        if cfg.stream:
            self._transcript_mgr.begin_stream(provider)
            self._render_active_tail()
        self._refresh_clipboard_text_cache()
        orch = self._vm.orchestrator_config()
        resolved_cfg = resolve_prompt_config_for_request(
            cfg,
            provider,
            clipboard_text=self._clipboard_text_snapshot(),
        )
        self._svc.request_turn(provider, resolved_cfg, self._result_queue, orch=orch)

    def _process_queue(self) -> None:
        if self._shutdown_flag:
            return

        try:
            while True:
                msg = self._result_queue.get_nowait()
                self._handle_message(msg)
        except queue.Empty:
            pass
        finally:
            if not self._shutdown_flag:
                self.after(_POLL_MS, self._process_queue)

    def _refresh_clipboard_text_cache(self) -> None:
        try:
            value = self.clipboard_get()
        except tk.TclError:
            self._clipboard_text_cache = None
            return
        self._clipboard_text_cache = value if isinstance(value, str) and value else None

    def _clipboard_text_snapshot(self) -> str | None:
        return self._clipboard_text_cache

    def _handle_message(self, msg: WorkerMessage) -> None:
        msg_type = msg["type"]

        if msg_type == "stream_chunk":
            chunk_msg = cast(StreamChunkMessage, msg)
            self._transcript_mgr.append_chunk(chunk_msg["chunk"])
            self._render_active_tail()
            return

        if msg_type in ("result", "stream_done"):
            payload = cast(ResultMessage | StreamDoneMessage, msg)
            provider = payload["provider"]
            text = payload["text"]
            token_count = payload["token_count"]

            if msg_type == "stream_done":
                # B4 Hotfix (P0): Route through TranscriptManager to clear
                # pending state.  Direct _svc.finalize_stream_turn() bypassed
                # TranscriptManager, leaving stale pending preview.
                if self._transcript_mgr.is_streaming:
                    self._transcript_mgr.finalize_stream(token_count)
                else:
                    log.warning(
                        "P0: stream_done received but no pending stream "
                        "(provider=%s, text_len=%d) — committing directly",
                        provider.value, len(text),
                    )
                    self._svc.finalize_stream_turn(provider, text, token_count)
            else:
                self._svc.commit_result_turn(provider, text, token_count)

            cfg = self._gather_config()
            participants = self._available_participants(cfg) if self._last_run_mode in ("bridge_step", "bridge_auto") else None
            decision = self._vm.on_provider_success(provider, text, token_count, cfg.stop_phrase, participants)
            model_id = cfg.model_for(provider)
            input_tok: int | None = payload.get("input_token_count")
            turn_cost = self._apply_cost_metrics(
                provider,
                model_id,
                TurnMetrics(
                    provider=provider.value,
                    turn_number=0,
                    success=True,
                    latency_ms=0,
                    token_count=token_count,
                    estimated_cost_usd=None,
                    input_tokens=input_tok,
                    output_tokens=token_count,
                    model_id=model_id,
                ),
            )
            self.last_metrics_var.set(
                f"manual {provider.value} ok · {token_count} tok · ${turn_cost:.4f}"
            )
            self._sync_stop_button()
            self._update_token_label()
            self._refresh_cost_dashboard()
            self._render_transcript()
            self._set_status(self._vm.status)

            if decision.continue_auto and decision.next_provider is not None:
                _next_p = decision.next_provider
                _next_cfg = cfg
                self.after(150, lambda: self._start_turn(_next_p, _next_cfg))
            return

        if msg_type == "error":
            err_msg = cast(ErrorMessage, msg)
            provider = err_msg["provider"]
            err = err_msg["error"]
            self._vm.on_error(provider, err)
            self._sync_stop_button()
            self._set_status(self._vm.status)
            messagebox.showerror("Provider error", err)


def main() -> None:
    boot_ctrl = BootstrapController()
    boot_ctrl.step(BootState.BOOT_START, "Starting ATTICUS bootstrap")
    app = DualLLMWorkbench(boot_ctrl)
    app.mainloop()


if __name__ == "__main__":
    main()
