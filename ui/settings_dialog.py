"""
ui/settings_dialog.py
─────────────────────
Configuration window for Atticus — models, sampling, runtime, keys, prompts.

Design (B5 — Strict Draft Pattern):
- Dialog opens with a snapshot of ProgramSettings.
- All edits affect local draft Tk variables (UI draft state).
- Cancel/close destroys the dialog — no authoritative state changes.
- Apply/Done commits the draft through one explicit parent handoff.
- Dialog does NOT mutate parent-owned internals directly.
- Dialog does NOT persist directly.
"""
from __future__ import annotations

import contextlib
import json
import threading
import tkinter as tk
from dataclasses import replace
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any

from core.env_diagnostics import HardwareTier, get_env_report
from core.logging_config import get_logger
from core.memory_cells import list_cell_packs
from core.types import APP_VERSION, ProgramSettings, ProviderName, SecretStr
from providers.model_catalog import CatalogResult
from services.orchestrator import TURN_POLICY_DESCRIPTIONS, TurnPolicy

log = get_logger("ui.settings_dialog")


class SettingsDialog(tk.Toplevel):
    """Non-modal settings window — providers, runtime, keys, and prompts.

    Strict Draft Pattern:
    - Opens with a snapshot of authoritative ProgramSettings.
    - All widgets bind to local draft Tk vars (self._draft_*).
    - Cancel/close destroys the dialog without touching parent state.
    - Apply/Done builds ProgramSettings from draft state and hands off
      to the parent's _apply_and_save_new_config() — one explicit path.
    """

    def __init__(self, parent: Any) -> None:
        super().__init__(parent)
        self.title(f"Atticus {APP_VERSION} — Settings")
        self.transient(parent)
        self.grab_set()

        self._parent = parent
        self._refresh_status_labels: dict[str, ttk.Label] = {}
        self._profile_dir = Path.home() / ".atticus" / "profiles"

        # Local widget refs — never stored on parent
        self._model_combos: dict[str, ttk.Combobox] = {}
        self._model_source_labels: dict[str, ttk.Label] = {}
        self._model_display_map: dict[str, dict[str, str]] = {}
        self._model_id_to_display: dict[str, dict[str, str]] = {}
        self._sampling_combos: dict[tuple[ProviderName, str], ttk.Combobox] = {}

        # Snapshot the authoritative config for draft initialization
        self._snapshot: ProgramSettings = parent._settings_ctrl.create_draft()

        # ── Create local draft Tk vars from snapshot ─────────────────
        self._init_draft_vars()

        self._build_ui()
        self._load_current_values()
        self._wire_provider_panel()

        # Center on screen
        self.update_idletasks()
        _PREF_W, _PREF_H, _MIN_W, _MIN_H, _MARGIN = 1280, 900, 900, 650, 40
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        cap_w = sw - 2 * _MARGIN
        cap_h = sh - 2 * _MARGIN
        w = min(max(_MIN_W, _PREF_W), cap_w)
        h = min(max(_MIN_H, _PREF_H), cap_h)
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(_MIN_W, _MIN_H)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── Draft variable initialization ────────────────────────────────

    def _init_draft_vars(self) -> None:
        """Create local draft Tk vars seeded from the authoritative snapshot.

        Widgets bind exclusively to these — no parent var is ever bound.
        """
        cfg = self._snapshot

        # Provider models
        self._draft_openai_model_var = tk.StringVar(value=cfg.openai_model)
        self._draft_anthropic_model_var = tk.StringVar(value=cfg.anthropic_model)
        self._draft_gemini_model_var = tk.StringVar(value=cfg.gemini_model)
        self._draft_ollama_model_var = tk.StringVar(value=cfg.ollama_model)

        # Provider enabled
        self._draft_openai_enabled_var = tk.BooleanVar(
            value=ProviderName.OPENAI.value in cfg.enabled_providers,
        )
        self._draft_anthropic_enabled_var = tk.BooleanVar(
            value=ProviderName.ANTHROPIC.value in cfg.enabled_providers,
        )
        self._draft_gemini_enabled_var = tk.BooleanVar(
            value=ProviderName.GEMINI.value in cfg.enabled_providers,
        )
        self._draft_ollama_enabled_var = tk.BooleanVar(
            value=ProviderName.OLLAMA.value in cfg.enabled_providers,
        )

        # Symbolic sampling controls
        self._draft_openai_heat_var = tk.StringVar(value=cfg.openai_pcfg.heat_level)
        self._draft_anthropic_heat_var = tk.StringVar(value=cfg.anthropic_pcfg.heat_level)
        self._draft_gemini_heat_var = tk.StringVar(value=cfg.gemini_pcfg.heat_level)
        self._draft_ollama_heat_var = tk.StringVar(value=cfg.ollama_pcfg.heat_level)
        self._draft_openai_topp_level_var = tk.StringVar(value=cfg.openai_pcfg.top_p_level)
        self._draft_anthropic_topp_level_var = tk.StringVar(value=cfg.anthropic_pcfg.top_p_level)
        self._draft_gemini_topp_level_var = tk.StringVar(value=cfg.gemini_pcfg.top_p_level)
        self._draft_ollama_topp_level_var = tk.StringVar(value=cfg.ollama_pcfg.top_p_level)

        # Runtime
        self._draft_starter_var = tk.StringVar(value=cfg.starter_provider.value)
        self._draft_max_tokens_var = tk.IntVar(value=cfg.max_output_tokens)
        self._draft_context_turns_var = tk.IntVar(value=cfg.context_turns)
        self._draft_auto_turns_var = tk.IntVar(value=cfg.max_bridge_turns)
        self._draft_stop_phrase_var = tk.StringVar(value=cfg.stop_phrase)
        self._draft_stream_var = tk.BooleanVar(value=cfg.stream)
        self._draft_fallback_provider_var = tk.StringVar(
            value=cfg.fallback_provider.value if cfg.fallback_provider is not None else "disabled",
        )
        self._draft_retry_failed_turn_once_var = tk.BooleanVar(value=cfg.retry_failed_turn_once)
        self._draft_max_spend_var = tk.StringVar(
            value=str(cfg.max_spend_usd) if cfg.max_spend_usd is not None else "",
        )
        self._draft_turn_policy_var = tk.StringVar(value=cfg.turn_policy)
        self._draft_routing_mode_var = tk.StringVar(value=cfg.routing_mode)

        # Memory pack (display name, not id)
        pack_name = ""
        if cfg.active_pack_id:
            from core.memory_cells import get_cell_pack
            pack = get_cell_pack(cfg.active_pack_id)
            if pack:
                pack_name = pack.name
        self._draft_active_pack_var = tk.StringVar(value=pack_name)

        # API keys
        self._draft_openai_key_var = tk.StringVar(value=cfg.openai_key.get_secret())
        self._draft_anthropic_key_var = tk.StringVar(value=cfg.anthropic_key.get_secret())
        self._draft_gemini_key_var = tk.StringVar(value=cfg.gemini_key.get_secret())
        self._draft_ollama_endpoint_var = tk.StringVar(value=cfg.ollama_endpoint)

        # Objective — stored as plain string (text widget, not Tk var)
        self._draft_objective: str = cfg.objective

        # Ollama runtime timeout
        self._draft_ollama_timeout_var = tk.StringVar(value=str(cfg.ollama_timeout_seconds))

        # Prompts — stored as plain strings (text widgets, not Tk vars)
        self._draft_prompt_openai: str = cfg.openai_system_prompt
        self._draft_prompt_anthropic: str = cfg.anthropic_system_prompt
        self._draft_prompt_gemini: str = cfg.gemini_system_prompt
        self._draft_prompt_ollama: str = cfg.ollama_system_prompt

        # Policy description (local UI-only var)
        self._draft_policy_desc_var = tk.StringVar()

    # ── Draft helper maps ────────────────────────────────────────────

    def _draft_model_var_for(self, provider: ProviderName) -> tk.StringVar:
        return {
            ProviderName.OPENAI: self._draft_openai_model_var,
            ProviderName.ANTHROPIC: self._draft_anthropic_model_var,
            ProviderName.GEMINI: self._draft_gemini_model_var,
            ProviderName.OLLAMA: self._draft_ollama_model_var,
        }[provider]

    def _draft_heat_var_for(self, provider: ProviderName) -> tk.StringVar:
        return {
            ProviderName.OPENAI: self._draft_openai_heat_var,
            ProviderName.ANTHROPIC: self._draft_anthropic_heat_var,
            ProviderName.GEMINI: self._draft_gemini_heat_var,
            ProviderName.OLLAMA: self._draft_ollama_heat_var,
        }[provider]

    def _draft_topp_level_var_for(self, provider: ProviderName) -> tk.StringVar:
        return {
            ProviderName.OPENAI: self._draft_openai_topp_level_var,
            ProviderName.ANTHROPIC: self._draft_anthropic_topp_level_var,
            ProviderName.GEMINI: self._draft_gemini_topp_level_var,
            ProviderName.OLLAMA: self._draft_ollama_topp_level_var,
        }[provider]

    # ── UI construction ──────────────────────────────────────────────

    def _build_ui(self) -> None:
        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=8, pady=8)

        # Tab 1: Providers
        providers_frame = ttk.Frame(notebook, padding=12)
        notebook.add(providers_frame, text="Providers")
        self._build_providers_tab(providers_frame)

        # Tab 2: Runtime & Execution
        runtime_frame = ttk.Frame(notebook, padding=12)
        notebook.add(runtime_frame, text="Runtime & Execution")
        self._build_runtime_tab(runtime_frame)

        # Tab 3: Base System Prompts
        prompts_frame = ttk.Frame(notebook, padding=12)
        notebook.add(prompts_frame, text="Base Prompts")
        self._build_prompts_tab(prompts_frame)

        # Tab 4: API Keys
        keys_frame = ttk.Frame(notebook, padding=12)
        notebook.add(keys_frame, text="API Keys")
        self._build_keys_tab(keys_frame)

        # Footer buttons
        btn_frame = ttk.Frame(self, padding=(8, 0, 8, 8))
        btn_frame.pack(fill="x", side="bottom")
        ttk.Button(btn_frame, text="Done", command=self._done).pack(
            side="right", padx=(4, 0)
        )
        ttk.Button(btn_frame, text="Apply", command=self._apply).pack(
            side="right", padx=(4, 0)
        )
        ttk.Button(btn_frame, text="Cancel", command=self._on_close).pack(side="right")

    # ── Providers tab ────────────────────────────────────────────────

    def _build_providers_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        app = self._parent

        # Model selectors — all bound to LOCAL draft vars
        model_rows: list[tuple[str, tk.StringVar, ProviderName, tk.BooleanVar]] = [
            ("OpenAI model", self._draft_openai_model_var, ProviderName.OPENAI, self._draft_openai_enabled_var),
            ("Anthropic model", self._draft_anthropic_model_var, ProviderName.ANTHROPIC, self._draft_anthropic_enabled_var),
            ("Gemini model", self._draft_gemini_model_var, ProviderName.GEMINI, self._draft_gemini_enabled_var),
            ("Ollama model", self._draft_ollama_model_var, ProviderName.OLLAMA, self._draft_ollama_enabled_var),
        ]
        for i, (lbl, model_var, provider, enabled_var) in enumerate(model_rows):
            py = (0, 0) if i == 0 else (6, 0)
            row = i * 2
            rowf = ttk.Frame(parent)
            rowf.grid(row=row, column=0, sticky="w", pady=py)
            ttk.Checkbutton(
                rowf,
                variable=enabled_var,
            ).pack(side="left")
            ttk.Label(rowf, text=lbl).pack(side="left")
            combo = ttk.Combobox(parent)
            combo.grid(row=row, column=1, sticky="w", padx=(6, 0), pady=py)
            self._model_combos[provider.value] = combo
            # Populate with fallback catalog
            fallback = app._catalog.get_fallback_models(provider)
            self._populate_model_combo(provider, fallback, combo, model_var)
            # Size combobox to longest model name + 33%, capped
            _max_len = max((len(m.display_name) for m in fallback.models), default=20)
            combo.configure(width=min(max(int(_max_len * 1.33), 20), 55))
            # Bind selection handler (local — writes to draft var)
            _prov = provider
            def _on_select(
                _e: object, _p: ProviderName = _prov,
            ) -> None:
                self._on_model_selected(_p)
            combo.bind("<<ComboboxSelected>>", _on_select)
            combo.bind("<FocusOut>", _on_select)
            combo.bind("<Return>", _on_select)
            # Source label (local)
            src_lbl = ttk.Label(parent, text=f"[{fallback.source.value}]", foreground="#888", font=("", 7))
            src_lbl.grid(row=i * 2 + 1, column=1, sticky="w", padx=(6, 0))
            self._model_source_labels[provider.value] = src_lbl

        # Sampling controls (symbolic comboboxes bound to draft vars)
        heat_values = ["low", "mid", "hot_safe"]
        topp_values = ["default_off", "narrow", "wide_safe"]
        combo_specs: list[tuple[ProviderName, str, str, tk.StringVar, list[str]]] = [
            (ProviderName.OPENAI, "temperature", "OpenAI creativity", self._draft_openai_heat_var, heat_values),
            (ProviderName.ANTHROPIC, "temperature", "Anthropic creativity", self._draft_anthropic_heat_var, heat_values),
            (ProviderName.GEMINI, "temperature", "Gemini creativity", self._draft_gemini_heat_var, heat_values),
            (ProviderName.OPENAI, "top_p", "OpenAI sampling breadth", self._draft_openai_topp_level_var, topp_values),
            (ProviderName.ANTHROPIC, "top_p", "Anthropic sampling breadth", self._draft_anthropic_topp_level_var, topp_values),
            (ProviderName.GEMINI, "top_p", "Gemini sampling breadth", self._draft_gemini_topp_level_var, topp_values),
            (ProviderName.OLLAMA, "temperature", "Ollama creativity", self._draft_ollama_heat_var, heat_values),
            (ProviderName.OLLAMA, "top_p", "Ollama sampling breadth", self._draft_ollama_topp_level_var, topp_values),
        ]
        slider_start_row = len(model_rows) * 2
        for offset, (provider, sampler, label, variable, values) in enumerate(combo_specs):
            row = slider_start_row + offset
            ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=(6, 0))
            combo = ttk.Combobox(parent, textvariable=variable, values=values, state="readonly", width=14)
            combo.grid(row=row, column=1, sticky="w", padx=(6, 0), pady=(6, 0))
            self._sampling_combos[(provider, sampler)] = combo

            # Enforce HOT_SAFE → DEFAULT_OFF constraint (local draft vars only)
            if sampler == "temperature":

                def _on_heat_change(_evt: object, _prov: ProviderName = provider) -> None:
                    if self._draft_heat_var_for(_prov).get() == "hot_safe":
                        self._draft_topp_level_var_for(_prov).set("default_off")
                        tp_combo = self._sampling_combos.get((_prov, "top_p"))
                        if tp_combo is not None:
                            tp_combo.configure(state="disabled")
                    else:
                        tp_combo = self._sampling_combos.get((_prov, "top_p"))
                        if tp_combo is not None:
                            tp_combo.configure(state="readonly")

                combo.bind("<<ComboboxSelected>>", _on_heat_change)

        footer_row = slider_start_row + len(combo_specs)
        ttk.Label(
            parent,
            text="API keys & base prompts in other tabs. Type custom model IDs directly.",
            foreground="#666",
            font=("", 8),
        ).grid(row=footer_row, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def _wire_provider_panel(self) -> None:
        """Post-build wiring: refresh capability state for each provider."""
        for provider in ProviderName:
            _p = provider
            def _init_caps(_p: ProviderName = _p) -> None:
                self._refresh_model_capability_state(_p)
            self.after_idle(_init_caps)

    # ── Local model selection / capability logic ─────────────────────

    def _populate_model_combo(
        self,
        provider: ProviderName,
        catalog: CatalogResult,
        combo: ttk.Combobox,
        model_var: tk.StringVar,
    ) -> None:
        """Populate a model combobox from a CatalogResult (local maps)."""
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

    def _on_model_selected(self, provider: ProviderName) -> None:
        """Handle combobox selection — translate display_name to model_id in draft var."""
        combo = self._model_combos.get(provider.value)
        if combo is None:
            return
        display_map = self._model_display_map.get(provider.value, {})
        selected = combo.get()
        model_id = display_map.get(selected, selected)
        var = self._draft_model_var_for(provider)
        var.set(model_id)
        src_lbl = self._model_source_labels.get(provider.value)
        if src_lbl:
            option = self._parent._catalog.get_model_option(provider, model_id)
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

    def _selected_model_option(self, provider: ProviderName) -> Any:
        """Get ModelOption for the currently selected draft model."""
        combo = self._model_combos.get(provider.value)
        selected = combo.get() if combo is not None else self._draft_model_var_for(provider).get()
        model_id = self._model_display_map.get(provider.value, {}).get(selected, selected)
        if not model_id:
            model_id = self._draft_model_var_for(provider).get()
        return self._parent._catalog.get_model_option(provider, model_id)

    def _refresh_model_capability_state(self, provider: ProviderName) -> None:
        """Update sampling combo states based on model capabilities (draft-local)."""
        # Only relevant if sampling combos are built
        if not self._sampling_combos:
            return
        option = self._selected_model_option(provider)
        if not option.supports_sampling:
            for sampler in ("temperature", "top_p"):
                sc = self._sampling_combos.get((provider, sampler))
                if sc is not None:
                    sc.configure(state="disabled")

    # ── Runtime & Execution tab ─────────────────────────────────────

    def _build_runtime_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        parent.columnconfigure(3, weight=1)

        # Hardware-tier UI clamping
        report = get_env_report()
        tier = report.hardware_tier
        max_tokens_limit = 16000
        max_context_turns_limit = 100

        if tier == HardwareTier.LOW:
            max_tokens_limit = 4096
            max_context_turns_limit = 10
            log.warning("LOW hardware tier detected (%s). Clamping AI context limits.", tier.value)
        elif tier == HardwareTier.MEDIUM:
            max_tokens_limit = 8192
            max_context_turns_limit = 30

        if self._draft_max_tokens_var.get() > max_tokens_limit:
            self._draft_max_tokens_var.set(max_tokens_limit)
        if self._draft_context_turns_var.get() > max_context_turns_limit:
            self._draft_context_turns_var.set(max_context_turns_limit)

        # Row 0: Bridge starter + max tokens
        ttk.Label(parent, text="Bridge Starter").grid(row=0, column=0, sticky="w")
        ttk.Combobox(parent, textvariable=self._draft_starter_var, values=["openai", "anthropic", "gemini", "ollama"], state="readonly").grid(row=0, column=1, sticky="ew", padx=(6, 12))
        ttk.Label(parent, text="Max tokens").grid(row=0, column=2, sticky="w")
        ttk.Spinbox(parent, from_=128, to=max_tokens_limit, textvariable=self._draft_max_tokens_var, increment=128).grid(row=0, column=3, sticky="ew", padx=(6, 0))

        # Row 1: Context turns + max bridge turns
        ttk.Label(parent, text="Context turns").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Spinbox(parent, from_=1, to=max_context_turns_limit, textvariable=self._draft_context_turns_var).grid(row=1, column=1, sticky="ew", padx=(6, 12), pady=(6, 0))
        ttk.Label(parent, text="Max bridge turns").grid(row=1, column=2, sticky="w", pady=(6, 0))
        ttk.Spinbox(parent, from_=1, to=100, textvariable=self._draft_auto_turns_var).grid(row=1, column=3, sticky="ew", padx=(6, 0), pady=(6, 0))

        # Row 2: Stop phrase + streaming
        ttk.Label(parent, text="Stop phrase").grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(parent, textvariable=self._draft_stop_phrase_var).grid(row=2, column=1, sticky="ew", padx=(6, 12), pady=(6, 0))
        ttk.Checkbutton(parent, text="Streaming", variable=self._draft_stream_var).grid(row=2, column=2, columnspan=2, sticky="w", pady=(6, 0))

        # Row 3: Fallback provider + retry
        ttk.Label(parent, text="Fallback provider").grid(row=3, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(
            parent,
            textvariable=self._draft_fallback_provider_var,
            values=["disabled", "openai", "anthropic", "gemini", "ollama"],
            state="readonly",
        ).grid(row=3, column=1, sticky="ew", padx=(6, 12), pady=(8, 0))
        ttk.Checkbutton(
            parent,
            text="Retry failed turn once",
            variable=self._draft_retry_failed_turn_once_var,
        ).grid(row=3, column=2, columnspan=2, sticky="w", pady=(8, 0))

        # Row 4: Spending limit
        ttk.Label(parent, text="Spend limit ($)").grid(row=4, column=0, sticky="w", pady=(8, 0))
        self._max_spend_entry = ttk.Entry(parent, textvariable=self._draft_max_spend_var, width=14)
        self._max_spend_entry.grid(row=4, column=1, sticky="w", padx=(6, 12), pady=(8, 0))
        ttk.Label(parent, text="blank = unlimited", foreground="#666", font=("", 8)).grid(
            row=4, column=2, columnspan=2, sticky="w", pady=(8, 0),
        )

        # Memory-cell pack (local draft var)
        ttk.Label(parent, text="Memory pack").grid(row=5, column=0, sticky="w", pady=(8, 0))
        self._pack_names = [p.name for p in list_cell_packs()]
        self._pack_ids = [p.pack_id for p in list_cell_packs()]
        self._pack_combo = ttk.Combobox(
            parent, textvariable=self._draft_active_pack_var,
            values=self._pack_names, state="readonly",
        )
        self._pack_combo.grid(row=5, column=1, columnspan=2, sticky="ew", padx=(6, 12), pady=(8, 0))
        self._pack_combo.bind("<<ComboboxSelected>>", self._on_pack_selected)
        self._pack_label = ttk.Label(parent, text="", foreground="#666", font=("", 8))
        self._pack_label.grid(row=6, column=0, columnspan=4, sticky="w", pady=(2, 0))
        self._update_pack_label()

        # Turn policy selector (local draft var)
        ttk.Label(parent, text="Turn policy").grid(row=7, column=0, sticky="w", pady=(8, 0))
        self._policy_combo = ttk.Combobox(
            parent, textvariable=self._draft_turn_policy_var,
            values=[p.value for p in TurnPolicy], state="readonly",
        )
        self._policy_combo.grid(row=7, column=1, columnspan=2, sticky="ew", padx=(6, 12), pady=(8, 0))
        self._policy_combo.bind("<<ComboboxSelected>>", self._on_policy_selected)
        self._policy_desc_label = ttk.Label(parent, textvariable=self._draft_policy_desc_var, foreground="#666", font=("", 8), wraplength=400)
        self._policy_desc_label.grid(row=8, column=0, columnspan=4, sticky="w", pady=(2, 0))
        self._sync_policy_description()

        # Routing mode selector
        ttk.Label(parent, text="Routing mode").grid(row=9, column=0, sticky="w", pady=(8, 0))
        _routing_values = ["round_robin", "single", "manual"]
        ttk.Combobox(
            parent, textvariable=self._draft_routing_mode_var,
            values=_routing_values, state="readonly",
        ).grid(row=9, column=1, columnspan=2, sticky="ew", padx=(6, 12), pady=(8, 0))
        _routing_descriptions = {
            "round_robin": "Cycle through participants in order (default for Bridge Auto).",
            "single": "Use only the starter provider for all turns.",
            "manual": "Operator selects provider for each turn (no auto-advance).",
        }
        self._routing_desc_var = tk.StringVar(
            value=_routing_descriptions.get(self._draft_routing_mode_var.get(), ""),
        )
        ttk.Label(
            parent, textvariable=self._routing_desc_var,
            foreground="#666", font=("", 8), wraplength=400,
        ).grid(row=10, column=0, columnspan=4, sticky="w", pady=(2, 0))

        def _on_routing_selected(*args: object) -> None:
            self._routing_desc_var.set(
                _routing_descriptions.get(self._draft_routing_mode_var.get(), ""),
            )

        self._draft_routing_mode_var.trace_add("write", _on_routing_selected)

        # Row 11: Ollama runtime timeout
        ttk.Label(parent, text="Ollama timeout (s)").grid(
            row=11, column=0, sticky="w", pady=(8, 0),
        )
        ttk.Spinbox(
            parent, from_=30, to=1800, increment=30,
            textvariable=self._draft_ollama_timeout_var,
        ).grid(row=11, column=1, sticky="ew", padx=(6, 12), pady=(8, 0))
        ttk.Label(
            parent,
            text="Sync + connect/model-load timeout (default 360)",
            foreground="#666", font=("", 8),
        ).grid(row=11, column=2, columnspan=2, sticky="w", pady=(8, 0))

    # ── Local runtime helpers ────────────────────────────────────────

    def _on_pack_selected(self, _event: object = None) -> None:
        """Update pack label when selection changes (draft-local, no parent mutation)."""
        self._update_pack_label()

    def _update_pack_label(self) -> None:
        """Update the description label under the pack selector."""
        from core.memory_cells import get_cell_pack
        pack_id = self._get_draft_pack_id()
        if pack_id:
            pack = get_cell_pack(pack_id)
            desc = pack.description if pack else ""
            cells = len(pack) if pack else 0
            self._pack_label.config(text=f"{desc}  ({cells} cells)")
        else:
            self._pack_label.config(text="Custom cell selection")

    def _get_draft_pack_id(self) -> str | None:
        """Map selected pack display name back to pack_id."""
        name = self._draft_active_pack_var.get()
        for pack in list_cell_packs():
            if pack.name == name:
                return pack.pack_id
        return None

    def _on_policy_selected(self, _event: object = None) -> None:
        """Update policy description when selection changes (draft-local)."""
        self._sync_policy_description()

    def _sync_policy_description(self) -> None:
        """Update the description label under the turn policy selector."""
        policy: TurnPolicy | None = None
        with contextlib.suppress(ValueError):
            policy = TurnPolicy(self._draft_turn_policy_var.get())
        self._draft_policy_desc_var.set(
            TURN_POLICY_DESCRIPTIONS.get(policy, "") if policy else ""
        )

    # ── Keys tab ─────────────────────────────────────────────────────

    def _build_keys_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        parent.columnconfigure(3, weight=1)
        rows = [
            ("OpenAI API Key", self._draft_openai_key_var, ProviderName.OPENAI, True),
            ("Anthropic API Key", self._draft_anthropic_key_var, ProviderName.ANTHROPIC, True),
            ("Gemini API Key", self._draft_gemini_key_var, ProviderName.GEMINI, True),
            ("Ollama Endpoint", self._draft_ollama_endpoint_var, ProviderName.OLLAMA, False),
        ]
        for i, (label, var, provider, is_secret) in enumerate(rows):
            ttk.Label(parent, text=label, font=("", 9, "bold")).grid(
                row=i, column=0, sticky="w", pady=(0, 12)
            )
            entry_kwargs: dict[str, object] = {"textvariable": var}
            if is_secret:
                entry_kwargs["show"] = "*"
            ttk.Entry(parent, **entry_kwargs).grid(
                row=i, column=1, sticky="ew", padx=(8, 8), pady=(0, 12)
            )
            ttk.Button(
                parent,
                text="Refresh Models",
                command=partial(self._refresh_provider_models, provider),
            ).grid(row=i, column=2, sticky="ew", pady=(0, 12))
            status_label = ttk.Label(parent, text="", foreground="#666")
            status_label.grid(row=i, column=3, sticky="w", padx=(8, 0), pady=(0, 12))
            self._refresh_status_labels[provider.value] = status_label

        ttk.Separator(parent, orient="horizontal").grid(
            row=len(rows), column=0, columnspan=4, sticky="ew", pady=12
        )
        ttk.Label(
            parent,
            text=(
                "Keys are stored via OS keyring or ATTICUS_INSECURE_PLAINTEXT=1 "
                "(legacy WORKBENCH_* aliases also accepted)."
            ),
            foreground="#666",
        ).grid(row=len(rows) + 1, column=0, columnspan=4, sticky="w")

    # ── Prompts tab ──────────────────────────────────────────────────

    def _build_prompts_tab(self, parent: ttk.Frame) -> None:
        for col in range(4):
            parent.columnconfigure(col, weight=1)
        parent.rowconfigure(1, weight=1)  # objective text area
        parent.rowconfigure(3, weight=3)  # base prompts (larger)

        ttk.Label(parent, text="Session Goal / Objective", font=("", 9, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 4)
        )
        ttk.Button(
            parent, text="[?] Supported Variables", width=22,
            command=self._show_variables_help,
        ).grid(row=0, column=2, sticky="e", pady=(0, 4))
        # Multi-line objective editor (replaces former overlay Session Goal tab)
        self._txt_objective = scrolledtext.ScrolledText(
            parent, wrap=tk.WORD, height=4,
        )
        self._txt_objective.grid(
            row=1, column=0, columnspan=4, sticky="nsew", pady=(0, 10),
        )

        headers = ["OpenAI Base Prompt", "Anthropic Base Prompt", "Gemini Base Prompt", "Ollama Base Prompt"]
        for col, text in enumerate(headers):
            ttk.Label(parent, text=text, font=("", 9, "bold")).grid(
                row=2, column=col, sticky="w", pady=(0, 4)
            )

        self._txt_openai = scrolledtext.ScrolledText(parent, wrap=tk.WORD)
        self._txt_openai.grid(row=3, column=0, sticky="nsew", padx=(0, 4))

        self._txt_anthropic = scrolledtext.ScrolledText(parent, wrap=tk.WORD)
        self._txt_anthropic.grid(row=3, column=1, sticky="nsew", padx=4)

        self._txt_gemini = scrolledtext.ScrolledText(parent, wrap=tk.WORD)
        self._txt_gemini.grid(row=3, column=2, sticky="nsew", padx=4)

        self._txt_ollama = scrolledtext.ScrolledText(parent, wrap=tk.WORD)
        self._txt_ollama.grid(row=3, column=3, sticky="nsew", padx=(4, 0))

        actions = ttk.Frame(parent)
        actions.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Button(actions, text="Clear Prompts", command=self._clear_prompts).pack(side="left")
        ttk.Button(actions, text="Restore Defaults", command=self._restore_default_prompts).pack(side="left", padx=(6, 0))
        ttk.Button(actions, text="Save Profile", command=self._save_profile).pack(side="left", padx=(12, 0))
        ttk.Button(actions, text="Load Profile", command=self._load_profile).pack(side="left", padx=(6, 0))

        order_frame = ttk.LabelFrame(parent, text="Auto-Bridge Provider Order", padding=8)
        order_frame.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        order_frame.columnconfigure(0, weight=1)

        self._order_listbox = tk.Listbox(order_frame, height=4, exportselection=False)
        self._order_listbox.grid(row=0, column=0, rowspan=2, sticky="nsew")

        ttk.Button(order_frame, text="Move Up", command=self._move_provider_up).grid(
            row=0, column=1, sticky="ew", padx=(8, 0)
        )
        ttk.Button(order_frame, text="Move Down", command=self._move_provider_down).grid(
            row=1, column=1, sticky="ew", padx=(8, 0), pady=(6, 0)
        )

        ttk.Label(
            parent,
            text=(
                "Profiles save objective, base prompts, and preferred provider order. "
                "Bridge Auto filters that order against currently active providers and available keys."
            ),
            foreground="#666",
            font=("", 8),
        ).grid(row=6, column=0, columnspan=3, sticky="w", pady=(8, 0))

    # ── State sync ───────────────────────────────────────────────────

    def _load_current_values(self) -> None:
        """Copy draft prompt / objective values into text widgets."""
        self._txt_objective.insert("1.0", self._draft_objective)
        self._txt_openai.insert("1.0", self._draft_prompt_openai)
        self._txt_anthropic.insert("1.0", self._draft_prompt_anthropic)
        self._txt_gemini.insert("1.0", self._draft_prompt_gemini)
        self._txt_ollama.insert("1.0", self._draft_prompt_ollama)
        self._set_order_list(list(getattr(self._snapshot, "participant_order", ["openai", "anthropic", "gemini", "ollama"])))

    # ── Apply / Done / Cancel ────────────────────────────────────────

    def _apply(self) -> None:
        """Commit draft settings to parent through one explicit handoff.

        Strict Draft Pattern — 100% decoupled from parent UI variables:
        - Builds ProgramSettings locally from draft Tk vars via replace()
        - Hands the complete config to _apply_and_save_new_config() (persist + VM)
        - Then _apply_config() syncs parent Tk vars + UI from the new config
        - Zero parent var mutations from this method
        """
        # Build nested ProviderConfig replacements (inside-out)
        openai_pcfg = replace(
            self._snapshot.openai_pcfg,
            heat_level=self._draft_openai_heat_var.get(),
            top_p_level=self._draft_openai_topp_level_var.get(),
        )
        anthropic_pcfg = replace(
            self._snapshot.anthropic_pcfg,
            heat_level=self._draft_anthropic_heat_var.get(),
            top_p_level=self._draft_anthropic_topp_level_var.get(),
        )
        gemini_pcfg = replace(
            self._snapshot.gemini_pcfg,
            heat_level=self._draft_gemini_heat_var.get(),
            top_p_level=self._draft_gemini_topp_level_var.get(),
        )
        ollama_pcfg = replace(
            self._snapshot.ollama_pcfg,
            heat_level=self._draft_ollama_heat_var.get(),
            top_p_level=self._draft_ollama_topp_level_var.get(),
        )

        # Parse fallback provider
        fb_raw = self._draft_fallback_provider_var.get()
        fallback: ProviderName | None = None
        if fb_raw and fb_raw != "disabled":
            try:
                fallback = ProviderName(fb_raw)
            except ValueError:
                fallback = None

        # Parse spend limit
        spend_raw = self._draft_max_spend_var.get().strip()
        max_spend: float | None = None
        if spend_raw:
            try:
                max_spend = float(spend_raw)
                if max_spend < 0:
                    max_spend = None
            except ValueError:
                max_spend = None

        # Build enabled-providers tuple
        enabled: list[str] = []
        for prov, var in (
            (ProviderName.OPENAI, self._draft_openai_enabled_var),
            (ProviderName.ANTHROPIC, self._draft_anthropic_enabled_var),
            (ProviderName.GEMINI, self._draft_gemini_enabled_var),
            (ProviderName.OLLAMA, self._draft_ollama_enabled_var),
        ):
            if var.get():
                enabled.append(prov.value)

        # Build the complete ProgramSettings from the snapshot + draft values
        new_cfg = replace(
            self._snapshot,
            openai_key=SecretStr(self._draft_openai_key_var.get().strip()),
            anthropic_key=SecretStr(self._draft_anthropic_key_var.get().strip()),
            gemini_key=SecretStr(self._draft_gemini_key_var.get().strip()),
            openai_model=self._draft_openai_model_var.get().strip(),
            anthropic_model=self._draft_anthropic_model_var.get().strip(),
            gemini_model=self._draft_gemini_model_var.get().strip(),
            ollama_model=self._draft_ollama_model_var.get().strip(),
            ollama_endpoint=self._draft_ollama_endpoint_var.get().strip() or "http://localhost:11434",
            ollama_timeout_seconds=max(30.0, float(self._draft_ollama_timeout_var.get() or "360")),
            objective=self._txt_objective.get("1.0", tk.END).strip(),
            openai_system_prompt=self._txt_openai.get("1.0", tk.END).strip(),
            anthropic_system_prompt=self._txt_anthropic.get("1.0", tk.END).strip(),
            gemini_system_prompt=self._txt_gemini.get("1.0", tk.END).strip(),
            ollama_system_prompt=self._txt_ollama.get("1.0", tk.END).strip(),
            starter_provider=ProviderName(self._draft_starter_var.get()),
            max_output_tokens=max(1, self._draft_max_tokens_var.get()),
            context_turns=max(1, self._draft_context_turns_var.get()),
            max_bridge_turns=max(1, self._draft_auto_turns_var.get()),
            stop_phrase=self._draft_stop_phrase_var.get(),
            stream=self._draft_stream_var.get(),
            turn_policy=self._draft_turn_policy_var.get(),
            routing_mode=self._draft_routing_mode_var.get(),
            fallback_provider=fallback,
            retry_failed_turn_once=self._draft_retry_failed_turn_once_var.get(),
            max_spend_usd=max_spend,
            enabled_providers=tuple(enabled),
            participant_order=tuple(self._get_order_list()),
            active_pack_id=self._get_draft_pack_id(),
            openai_pcfg=openai_pcfg,
            anthropic_pcfg=anthropic_pcfg,
            gemini_pcfg=gemini_pcfg,
            ollama_pcfg=ollama_pcfg,
        )

        # Hand off: persist + sync all parent state in one call.
        self._parent._apply_and_save_new_config(new_cfg)

        # Update snapshot so Cancel after Apply doesn't revert
        self._snapshot = self._parent._settings_ctrl.create_draft()

    def _done(self) -> None:
        """Apply changes and close the dialog."""
        self._apply()
        self.destroy()

    def _on_close(self) -> None:
        """Cancel: destroy dialog without mutating authoritative parent state.

        Strict Draft Pattern: all edits were on local draft vars,
        so closing simply destroys the dialog — nothing to roll back.
        """
        self.destroy()

    # ── Helpers ───────────────────────────────────────────────────────

    def _show_variables_help(self) -> None:
        """Show a read-only reference of supported prompt template variables."""
        win = tk.Toplevel(self)
        win.title("Supported Prompt Variables")
        win.transient(self)
        win.resizable(False, False)

        outer = ttk.Frame(win, padding=16)
        outer.pack(fill="both", expand=True)

        ttk.Label(
            outer,
            text="Template Variables",
            font=("", 11, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        ttk.Label(
            outer,
            text=(
                "Use these tags in the Objective or Base Prompts. "
                "They are resolved at runtime just before each API call."
            ),
            foreground="#555",
            wraplength=420,
        ).pack(anchor="w", pady=(0, 12))

        tags: list[tuple[str, str]] = [
            ("{{date}}", "Current date (YYYY-MM-DD)"),
            ("{{time}}", "Current time (HH:MM:SS)"),
            ("{{os}}", "Operating system name (e.g. Windows, Linux, Darwin)"),
            ("{{clipboard}}", "Current clipboard text (or [Clipboard Empty])"),
        ]

        grid = ttk.Frame(outer)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        for i, (tag, desc) in enumerate(tags):
            ttk.Label(grid, text=tag, font=("Consolas", 10, "bold")).grid(
                row=i, column=0, sticky="w", padx=(0, 16), pady=3,
            )
            ttk.Label(grid, text=desc).grid(
                row=i, column=1, sticky="w", pady=3,
            )

        ttk.Label(
            outer,
            text="Unrecognized tags are left as-is in the prompt text.",
            foreground="#888",
            font=("", 8),
        ).pack(anchor="w", pady=(12, 0))

        ttk.Button(outer, text="Close", command=win.destroy).pack(
            anchor="e", pady=(12, 0),
        )

        win.update_idletasks()
        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        sx = self.winfo_rootx() + (self.winfo_width() - w) // 2
        sy = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"+{max(0, sx)}+{max(0, sy)}")


    def _get_order_list(self) -> list[str]:
        return [str(self._order_listbox.get(i)) for i in range(self._order_listbox.size())]

    def _set_order_list(self, items: list[str]) -> None:
        self._order_listbox.delete(0, tk.END)
        seen: set[str] = set()
        for item in [*list(items), "openai", "anthropic", "gemini", "ollama"]:
            if item in {"openai", "anthropic", "gemini", "ollama"} and item not in seen:
                self._order_listbox.insert(tk.END, item)
                seen.add(item)

    def _move_provider_up(self) -> None:
        selection = self._order_listbox.curselection()  # type: ignore[no-untyped-call]
        if not selection:
            return
        idx = int(selection[0])
        if idx <= 0:
            return
        value = self._order_listbox.get(idx)
        self._order_listbox.delete(idx)
        self._order_listbox.insert(idx - 1, value)
        self._order_listbox.selection_set(idx - 1)

    def _move_provider_down(self) -> None:
        selection = self._order_listbox.curselection()  # type: ignore[no-untyped-call]
        if not selection:
            return
        idx = int(selection[0])
        if idx >= self._order_listbox.size() - 1:
            return
        value = self._order_listbox.get(idx)
        self._order_listbox.delete(idx)
        self._order_listbox.insert(idx + 1, value)
        self._order_listbox.selection_set(idx + 1)

    def _clear_prompts(self) -> None:
        for box in (self._txt_openai, self._txt_anthropic, self._txt_gemini, self._txt_ollama):
            box.delete("1.0", tk.END)

    def _restore_default_prompts(self) -> None:
        defaults = ProgramSettings()
        self._clear_prompts()
        self._txt_openai.insert("1.0", defaults.openai_system_prompt)
        self._txt_anthropic.insert("1.0", defaults.anthropic_system_prompt)
        self._txt_gemini.insert("1.0", defaults.gemini_system_prompt)
        self._txt_ollama.insert("1.0", defaults.ollama_system_prompt)

    def _save_profile(self) -> None:
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        target = filedialog.asksaveasfilename(
            title="Save Orchestration Profile",
            defaultextension=".json",
            filetypes=[("JSON Profile", "*.json")],
            initialdir=str(self._profile_dir),
            initialfile="atticus_profile.json",
            parent=self,
        )
        if not target:
            return
        payload = {
            "objective": self._txt_objective.get("1.0", tk.END).strip(),
            "openai_system_prompt": self._txt_openai.get("1.0", tk.END).strip(),
            "anthropic_system_prompt": self._txt_anthropic.get("1.0", tk.END).strip(),
            "gemini_system_prompt": self._txt_gemini.get("1.0", tk.END).strip(),
            "ollama_system_prompt": self._txt_ollama.get("1.0", tk.END).strip(),
            "participant_order": self._get_order_list(),
        }
        Path(target).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        messagebox.showinfo("Profile Saved", f"Profile saved to:\n{target}", parent=self)

    def _load_profile(self) -> None:
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        target = filedialog.askopenfilename(
            title="Load Orchestration Profile",
            filetypes=[("JSON Profile", "*.json"), ("All Files", "*.*")],
            initialdir=str(self._profile_dir),
            parent=self,
        )
        if not target:
            return
        try:
            raw = json.loads(Path(target).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            messagebox.showerror("Load Failed", f"Could not load profile:\n{exc}", parent=self)
            return
        if not isinstance(raw, dict):
            messagebox.showerror("Load Failed", "Profile must be a JSON object.", parent=self)
            return
        # Load profile into dialog draft fields (not parent authority)
        self._txt_objective.delete("1.0", tk.END)
        self._txt_objective.insert("1.0", str(raw.get("objective", "")))
        self._clear_prompts()
        self._txt_openai.insert("1.0", str(raw.get("openai_system_prompt", "")))
        self._txt_anthropic.insert("1.0", str(raw.get("anthropic_system_prompt", "")))
        self._txt_gemini.insert("1.0", str(raw.get("gemini_system_prompt", "")))
        self._txt_ollama.insert("1.0", str(raw.get("ollama_system_prompt", "")))
        order = raw.get("participant_order", ["openai", "anthropic", "gemini"])
        if isinstance(order, list):
            self._set_order_list([str(item) for item in order])
        messagebox.showinfo("Profile Loaded", "Profile loaded.\nClick Apply to save changes.", parent=self)

    def _refresh_provider_models(self, provider: ProviderName) -> None:
        """Refresh one provider's model catalog from the settings dialog."""
        key_var_map = {
            ProviderName.OPENAI: self._draft_openai_key_var,
            ProviderName.ANTHROPIC: self._draft_anthropic_key_var,
            ProviderName.GEMINI: self._draft_gemini_key_var,
            ProviderName.OLLAMA: self._draft_ollama_endpoint_var,
        }
        model_var_map = {
            ProviderName.OPENAI: self._draft_openai_model_var,
            ProviderName.ANTHROPIC: self._draft_anthropic_model_var,
            ProviderName.GEMINI: self._draft_gemini_model_var,
            ProviderName.OLLAMA: self._draft_ollama_model_var,
        }
        key = key_var_map[provider].get().strip()
        previous_selection = model_var_map[provider].get().strip()
        status_label = self._refresh_status_labels[provider.value]
        status_label.config(text="Refreshing...")

        # Ollama uses an endpoint, not an API key
        if provider is ProviderName.OLLAMA:
            if not key:
                key = "http://localhost:11434"
        elif not key:
            result = self._parent._catalog.get_fallback_models(provider)
            self._apply_refresh_result(provider, result, previous_selection)
            status_label.config(text=f"{len(result.models)} models [{result.source.value}] - no key")
            return

        def _worker() -> None:
            result = self._parent._catalog.get_models(provider, api_key=key, force_refresh=True)
            self.after(
                0,
                lambda: self._apply_refresh_result(provider, result, previous_selection),
            )

        threading.Thread(
            target=_worker,
            daemon=True,
            name=f"settings-model-refresh-{provider.value}",
        ).start()

    def _apply_refresh_result(
        self,
        provider: ProviderName,
        result: CatalogResult,
        previous_selection: str,
    ) -> None:
        """Apply a catalog refresh result to the dialog's local combo (not parent)."""
        combo = self._model_combos.get(provider.value)
        if combo is None:
            return
        model_var = self._draft_model_var_for(provider)
        model_var.set(previous_selection)
        self._populate_model_combo(provider, result, combo, model_var)
        src_lbl = self._model_source_labels.get(provider.value)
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
        status_text = f"{len(result.models)} models [{result.source.value}]"
        if result.fetched_at:
            status_text = f"{status_text} @ {result.fetched_at}"
        self._refresh_status_labels[provider.value].config(text=status_text)
        self._refresh_model_capability_state(provider)
