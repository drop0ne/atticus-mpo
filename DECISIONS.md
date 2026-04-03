# DECISIONS.md — Dual LLM Workbench

Engineering decision log. Append-only.

---

## D1 — Python 3.11 as runtime target

**Decision:** Target Python 3.11, not 3.12.
**Rationale:** anthropic and openai SDKs CI on 3.11 as primary. No concrete 3.12 feature needed.
**Revisit when:** SDK CI moves primary to 3.12.

---

## D2 — core/types.py as single type module

**Decision:** Single `core/types.py` instead of separate events/protocols files.
**Rationale:** Codebase at this scale benefits from one import rather than three.
**Revisit when:** core/types.py exceeds ~500 lines.

---

## D3 — Tkinter retained as UI framework

**Decision:** Keep Tkinter.
**Rationale:** Ships with Python. No production blocker identified.
**Revisit when:** Platform-specific rendering failures or web/API mode is needed.

---

## D4 — ConversationService as testability boundary

**Decision:** All orchestration logic in ConversationService, not DualLLMWorkbench.
**Rationale:** DualLLMWorkbench subclasses tk.Tk, requiring a display. Service is fully testable headless.

---

## D5 — Bounded result_queue (maxsize=4096)

**Decision:** queue.Queue(maxsize=4096). put_nowait() with drop-and-log on full.
**Rationale:** Prevents unbounded memory growth if UI falls behind streaming provider.

---

## D6 — Lightweight SecretStr, no Pydantic dependency

**Decision:** Custom SecretStr in core/types.py rather than pydantic.SecretStr.
**Rationale:** Pydantic not otherwise needed. Swap trivially if Pydantic is added later.

---

## D7 — CodeRunnerPlugin requires two independent gates

**Decision:** Both `code_runner_enabled=True` (UI) AND `WORKBENCH_ENABLE_CODE_RUNNER=1` (env) required.
**Rationale:** Single gate (UI checkbox) could be bypassed by a config file. The env var gate
requires operator-level intent at process start, independent of any persisted config.
**Previous state (v3.1):** Single UI gate (`sandbox_enabled`). Renamed from PythonSandboxPlugin
to CodeRunnerPlugin to eliminate misleading "sandbox" language.

---

## D8 — generate() returns tuple[str, int]

**Decision:** Return (text, token_count) from non-streaming path.
**Rationale:** Provider has direct access to usage data; should return it rather than estimating in caller.

---

## D9 — schema_version table for DB migrations

**Decision:** Explicit schema_version table rather than PRAGMA user_version.
**Rationale:** Self-documenting, visible in any DB browser, append-only migration list.

---

## D10 — No __del__ anywhere

**Decision:** All cleanup via explicit lifecycle: close(), __exit__(), _shutdown().
**Rationale:** __del__ has non-deterministic timing and can suppress exceptions.

---

## D11 — WorkbenchViewModel as UI state boundary

**Decision:** ViewConfigInput + WorkbenchViewModel hold all UI-observable state without Tkinter.
**Rationale:** Enables headless unit testing of config assembly, session selection, and auto-bridge state machine.

---

## D12 — Deny-by-default secret storage (v3.2)

**Decision:** save_config() raises SecretStorageUnavailableError when no secure storage is
available and WORKBENCH_INSECURE_PLAINTEXT=1 is not set.
**Rationale:** v3.1 silently fell back to plaintext JSON with only a log warning. Silent downgrade
is not acceptable for a production posture. Explicit opt-in makes the security tradeoff visible.
**Migration path:** Install keyring, use env vars, or set WORKBENCH_INSECURE_PLAINTEXT=1 (dev only).

---

## D13 — StrEnum replaces str+Enum (v3.2)

**Decision:** Speaker, Role, ProviderName inherit from StrEnum (Python 3.11+).
**Rationale:** StrEnum is the Ruff-recommended and PEP 663-aligned approach. Eliminates the
(str, Enum) dual-inheritance pattern. Provides the same str coercion behavior with cleaner MRO.

---

## D14 — Explicit Anthropic API params, no **kwargs dict (v3.2)

**Decision:** anthropic_provider.py passes all API parameters explicitly with two call sites
(system prompt present vs absent) rather than building a dict and unpacking it.
**Rationale:** The Anthropic SDK's create() is heavily overloaded. A dict[str, object] argument
fails mypy strict because it cannot be matched to any overload. Explicit calls are type-safe
and more readable.

---

## D15 — Explicit package discovery in pyproject.toml (v3.2.1)

**Decision:** Add `[tool.setuptools.packages.find]` with explicit `include` list.

**Rationale:** setuptools 68+ rejects flat-layout projects (multiple top-level packages
without a `src/` directory) unless package discovery is declared explicitly. The previous
`pyproject.toml` had no discovery config, which caused `pip install -e .` to fail with:

  `Multiple top-level packages discovered in a flat-layout: ['ui', 'core', 'plugins', ...]`

The project intentionally uses a flat layout (all packages at root level alongside `main.py`
and config files). The explicit `include` list is the correct solution — it declares intent
and satisfies setuptools without requiring a `src/` restructure (which would be a breaking
change to imports and the test `pythonpath` config).

**Also fixed in v3.2.1:**
- `build-backend` was set to `setuptools.backends.legacy:build` which does not exist
  in any released version of setuptools. Correct value is `setuptools.build_meta`.
- `version` in `[project]` was `3.1.0` while `HANDOFF_STATE.yaml` said `3.2.0`.
  Both now read `3.2.0`.

## D16 — Operator-facing rename to Atticus (v4 alpha)

**Decision:** Rename the application in operator-facing surfaces from Dual LLM Workbench to Atticus.
**Rationale:** The application is evolving from a simple bridge UI into a governed orchestration runtime.
**Compatibility:** Storage paths and legacy environment variable aliases remain for now to avoid needless user breakage.

---

## D17 — Memory cells as prompt-initialization foundation (v4 alpha)

**Decision:** Introduce typed memory cells for provider initialization and layered prompt assembly.
**Rationale:** System prompts must become inspectable, reproducible artifacts rather than opaque free-text blobs.

---

## D18 — Gemini added through the same provider registry (v4 alpha)

**Decision:** Add Gemini through the existing provider adapter/registry pattern.
**Rationale:** Future provider support should expand through a stable interface rather than UI-embedded special cases.

---

## D22 — CellPack as operator-facing abstraction (v4.0.0a1)

**Decision:** Operators select named packs, not individual cell IDs.

**Rationale:** Exposing raw `cell_id` lists to operators is low-level and error-prone. Packs provide
named, versioned, composable collections with a human-readable description. The `MemoryCellRegistry`
remains the source of truth; packs are resolved at compile time.

---

## D23 — OrchestratorState owns run-phase tracking (v4.0.0a1)

**Decision:** `OrchestratorState` in `services/orchestrator.py` is the canonical run-state object.
`WorkbenchViewModel` holds an instance and updates it via `begin_request()`, `on_turn_complete()`, etc.

**Rationale:** Separates mutable run-state from UI widget vars and from `ConversationService`'s
threading concerns. Makes state transitions inspectable and testable without Tkinter.

---

## D24 — Module-level singleton registry (v4.0.0a1)

**Decision:** `get_registry()` returns a module-level `MemoryCellRegistry` instance.

**Rationale:** Avoids re-creating the registry on every `compile_system_prompt()` call.
Allows operator code to register custom cells once at startup and have them available globally.
The registry is not shared across threads — it is only written during initialization.

---

## D25 — Provider ImportError fallbacks need type:ignore[misc,assignment] (v4.0.0a1)

**Decision:** Use `# type: ignore[misc,assignment]` on provider ImportError fallback assignments
like `OpenAI = None` and `_OAIAuthErr = Exception`.

**Rationale:** `mypy --strict` raises `[misc]` ("Cannot assign to a type") for class→None assignments
and `[assignment]` for Exception→AuthenticationError assignments. Both codes are needed.
The pattern is isolated to the try/except ImportError guard and is clearly justified.

---

## D26 — CRITIQUE routing injects pack cells per provider position (v4.0.0a1)

**Decision:** `_resolve_cells_for_turn()` in ConversationService injects `bridge_architect` or
`bridge_critic` CellPack cells based on the provider's position (starter vs responder) when
TurnPolicy is CRITIQUE.

**Rationale:** The architect and critic roles need different system prompts. Rather than having the
UI manage two separate prompt configs, the orchestrator resolves the correct pack per provider at
turn time. This keeps role assignment in the service layer where it can be tested headlessly.

---

## D27 — set_turn_policy() as canonical UI write path (v4.0.0a2)

**Decision:** `WorkbenchViewModel.set_turn_policy(policy)` is the single method the UI calls to
change the active turn policy. It writes to `orchestrator.turn_policy`. `orchestrator_config()`
reads from `orchestrator.turn_policy` rather than from `AppConfig` (which has no turn_policy field).

**Rationale:** TurnPolicy is orchestrator state, not application config. The previous blind
approach (`orchestrator_config()` hardcoding `TurnPolicy.BRIDGE`) was identified as a bug in
ChatGPT 5.4's proposed code. The fix separates concerns: UI binds → `set_turn_policy()` →
orchestrator state → `orchestrator_config()` reads it back. `_gather_config()` also syncs as a
belt-and-suspenders guard.

---

## D28 — Turn policy persists through AppConfig storage (v4.0.0a3)

**Decision:** Persist `turn_policy` as a string field on `AppConfig` and round-trip it through `config_to_storable_dict()` / `config_from_dict()`, while keeping the authoritative runtime enum on `OrchestratorState`.

**Rationale:** Turn policy is orchestrator state during execution, but the existing config save/load path is the only operator-facing persistence mechanism. Storing the string form preserves the UI selection across restarts without introducing a separate orchestrator-state persistence layer. `WorkbenchViewModel.build_config()` and `ui/app.py` then sync the persisted string back into `OrchestratorState` explicitly.

---

## D29 — SettingsDialog separates secrets and prompts from runtime controls (v4.0.0a4)

**Decision:** API key entries and base provider prompt editors are moved out of the main window
into a modal `SettingsDialog` (`ui/settings_dialog.py`). The main window retains model selectors,
sliders, turn policy, pack selector, and all orchestration controls.

**Rationale:** The main window was serving as runtime cockpit, secret entry form, prompt editor,
and config panel simultaneously. This violated the design rule: "Secrets, runtime controls, and
prompt authoring must no longer share the same visual plane by default." The split follows
Gemini's architecture review (approved by operator) with corrections for Tkinter safety:
fresh widgets in the dialog, sync on open/save, no widget reparenting.

**Compatibility bridge:** The main app still instantiates hidden ScrolledText widgets for base
prompts so that `_read_view_input()` and `_gather_config()` work unchanged. This is documented
debt — remove in v4.0.0a5 by moving prompt state into typed config/viewmodel storage.

---

## D30 — Non-secret profile export via menu bar (v4.0.0a4)

**Decision:** Add `export_profile_no_secrets()` to the File menu. Serializes the full config via
`config_to_storable_dict()` with API key fields set to empty strings, written as JSON.

**Rationale:** Operators need to share configuration (models, prompts, packs, policies) without
exposing secrets. The storable dict already contains all config fields — zeroing the three key
fields is the minimal safe transform. Future work may add separate export scopes (prompt-pack,
session, full-secret migration) as distinct commands.


## D31 — Base provider prompt state stored as strings (v4.0.0a5)

**Decision:** Remove the hidden `ScrolledText` prompt widgets from `ui/app.py` and store base provider prompts as plain string attributes on the app controller.

**Rationale:** Prompt text is data, not UI state. Hidden widgets were only a temporary compatibility bridge after moving prompt editing into `SettingsDialog`. Storing prompt text as strings keeps `_read_view_input()` and `_apply_config()` simple while eliminating invisible widget state.

## D32 — Import Profile preserves current API keys when imported keys are blank (v4.0.0a5)

**Decision:** `File → Import Profile…` merges non-secret fields from a JSON profile into the current config and preserves the current API keys whenever the imported key fields are empty.

**Rationale:** Exported profiles intentionally strip secrets. Importing one should not silently erase working credentials. Preserving current keys makes no-secrets profile exchange usable without weakening secret handling.

---

## D33 — ModelCatalogService with live/cache/fallback chain (v4.0.0a6)

**Decision:** Create `providers/model_catalog.py` containing `ModelOption` (normalized model descriptor),
`ModelCatalogService` (stateless service), and a 3-tier fallback chain: live API fetch → cached
last-known-good → hardcoded fallback catalog.

**Rationale:** Free-text model entry is brittle and operator-hostile. The catalog provides a
discoverable, typed model list per provider while maintaining a graceful degradation path when
API keys are missing or live fetch fails. The service layer keeps discovery logic out of the UI.
Cache is written to `~/.atticus/model_cache.json` (canonical ATTICUS path, not legacy
`~/.dual_llm_workbench/`).

---

## D34 — Anthropic opus-family top_p parameter guard (v4.0.0a6)

**Decision:** Add `_needs_top_p_guard(model)` in `anthropic_provider.py` that strips `top_p` from
API requests for opus-class models (matching `"opus-4"` in the model name, case-insensitive).

**Rationale:** Anthropic's opus models reject requests that set both `temperature` and `top_p`.
The guard is applied in both `generate()` and `generate_stream()` at the adapter boundary,
transparent to the rest of the system. The pattern-match approach is acceptable until
metadata-driven capability rules replace it.


## D35 — Canonical path migration to `~/.atticus/`

**Decision:** Canonicalize all runtime files under `~/.atticus/` and perform a one-time copy migration from `~/.dual_llm_workbench/` when needed.
**Rationale:** Model cache had already moved to the ATTICUS path while config, DB, and logs still used the legacy workbench path. A single canonical runtime directory is clearer for operators and easier to document.
**Migration rule:** Copy, do not move. Leave `~/.dual_llm_workbench/` in place as a backup and write a marker file in `~/.atticus/` after successful migration.

## D36 — SettingsDialog provider refresh stays dialog-local, catalog logic stays provider-side

**Decision:** Add per-provider refresh controls to `SettingsDialog`, but keep discovery and fallback logic in `providers/model_catalog.py`.
**Rationale:** Operators need immediate feedback near API key entry, but the UI must not own provider fetch/caching rules. This preserves the ATTICUS boundary between presentation and provider services.

---

## D35 — Anthropic top_p guard applies to all models (v4.0.0a8)

**Decision:** Change `_needs_top_p_guard()` from pattern-matching `"opus-4"` to unconditionally
returning True for all Anthropic models.

**Rationale:** Desktop testing showed Anthropic's API rejects `temperature` + `top_p` together
on ALL current Claude models (Sonnet 4-6, Opus 4-6, Haiku 4-5, etc.), not just opus-class.
The original opus-only guard (D34) was based on incomplete information. The guard now strips
`top_p` unconditionally for safety, keeping only `temperature`. If a future model allows both,
an allowlist can be added.

---

## D36 — ATTICUS v6.4.1 cell ingestion from archive (v4.0.0a8)

**Decision:** Ingest 18 cells from the operator-provided 70-cell archive
(`atticus_cells_20260302_PASS7_FULL.tar.gz`) into the builtin memory cell system. Create two
new packs: "ATTICUS 6.4.1 — Governance" (11 cells) and "ATTICUS 6.4.1 — Full Stack" (22 cells).

**Rationale:** The archive contains the canonical ATTICUS v6.4.1 cell definitions across 8 layers
(auth, runtime, schema, cmd, ledger, overlay, registry, bundle). Only cells with prompt-suitable
content were ingested — registry metadata, schema definitions, and bundle manifests are not
useful as prompt-injected content. Remaining cells are documented as gaps for future packs.

**What was ingested:** 9 governance, 5 runtime cognitive, 4 overlay cells.
**What was not ingested:** 4 registry, 10 schema, 6 bundle, 9 memory authority, 5 investigation, 6 command cells.
**Completeness status:** Partial — governance and runtime layers complete, memory authority and investigation doctrine remain.


## D37 — Provider participation is operator-controlled (v4.0.0a9)

**Decision:** Add `enabled_providers` to persisted config/viewmodel state and expose provider enable/disable checkboxes on the main console. Provider participation now requires both a configured key and an enabled provider flag.

**Rationale:** Operators need to run one- and two-provider loops without deleting API keys or editing config files. The UI now treats provider participation as explicit runtime state instead of inferring it solely from key presence.

## D38 — Environment diagnostics are first-class operator tooling (v4.0.0a9)

**Decision:** Add a pure-Python environment diagnostics module and surface it through `Help → Environment…`.

**Rationale:** When package/runtime mismatches occur (for example Gemini failing because `google-genai` is unavailable in the active interpreter), operators need immediate visibility into the exact interpreter, venv, pip, ATTICUS version, and package availability.

---

## D39 — Structured Anthropic model catalog with generation buckets (v4.0.0a10)

**Decision:** Replace the flat string-based Anthropic fallback list with a structured catalog
(`_ANTHROPIC_CATALOG`) where each model carries display_name, generation (preferred/previous/legacy),
capability metadata (context_window, max_output_tokens, thinking_support), and status.

**Rationale:** The operator cannot distinguish current-generation from legacy Anthropic models in a
flat dropdown. The structured catalog enables human-readable labels ("Sonnet 4.6 — Balanced [preferred]"),
generation-ordered display (preferred first, legacy last), and capability info in the source label.
The actual `model_id` used in API requests is preserved via a display-to-id mapping in the UI.
Default Anthropic model changed from `claude-sonnet-4-20250514` (legacy) to `claude-sonnet-4-6` (preferred).

---

## D43 — Gate cleanup: inline backward-compat provider dispatch (v4.0.0a12)

**Decision:** Inline the dispatch logic in `OpenAIProvider._sampling_kwargs`,
`AnthropicProvider._sampling_kwargs`, and `GeminiProvider._config_kwargs` instead of
calling sibling subclass methods with `self` (which produces mypy `arg-type` errors).

**Rationale:** The pattern `OpenAIGPTProvider._sampling_kwargs(self, ...)` where `self` is
`OpenAIProvider` is a mypy violation — the method signature expects `OpenAIGPTProvider`.
Inlining the logic into the backward-compat wrapper is the minimal fix that preserves behavior.
The subclass methods remain available for the `create_provider()` factory path.


## D44 — Structured OpenAI and Gemini model catalogs (v4.0.0a13)

**Decision:** Replace the flat OpenAI and Gemini fallback lists with structured catalogs (`_OPENAI_CATALOG`, `_GEMINI_CATALOG`) that carry display names, generation buckets, and capability metadata, and enrich live/cache-discovered model IDs with known metadata where possible.

**Rationale:** Raw model IDs are difficult for operators to understand and do not communicate current-vs-legacy status. Structured catalogs bring OpenAI and Gemini to parity with Anthropic and let ATTICUS present preferred defaults, demoted legacy entries, and useful capability hints without changing provider adapters or UI architecture.

---

## D44 — EnvReport expanded with 64-bit architecture safety data (v4.0.0a14)

**Decision:** Add `architecture`, `maxsize`, `site_packages`, and `is_64bit` property to
`EnvReport`. Display architecture section in Help → Environment with red warning text for
32-bit interpreters.

**Rationale:** Cold audit identified a risk where an operator could silently launch ATTICUS in
a 32-bit Python environment, leading to memory truncation or binary interface errors. The
expanded diagnostics make this immediately visible and diagnosable.

---

## D45 — Command dispatch service with built-in /commands (v4.0.0a14)

**Decision:** Create `services/command_dispatch.py` with a registry-based command dispatch
system. Wire `/command` detection into `_consume_input()` so all input paths (send buttons,
bridge step/auto) intercept commands before sending to providers.

**Rationale:** ATTICUS v6.4.1 defines command cells (/fresh, /knobs, /cells, etc.) that
execute locally. The dispatch service provides the routing infrastructure. Commands appear
in the transcript as user turn + system-turn result, preserving auditability.

Initial built-in commands: `/help`, `/env`, `/fresh`, `/cells`, `/knobs`.

## D46 — ATTICUS v6.4.1 command cell wiring (v4.0.0a15)

**Decision:** Extend the local command dispatch system with five additional v6.4.1-aligned commands: `/quantize`, `/rehydrate`, `/avm`, `/sa_test`, and `/context_occam`. Commands operate on a read-only transcript snapshot passed through `CommandContext`, and command results are rendered back into the transcript as system turns prefixed with `[CMD]`.

**Rationale:** The a14 command layer provided the registry and initial local commands, but several v6.4.1 command cells were still unmapped. Wiring them now completes the local command surface without giving command handlers mutation access to the conversation service itself. The transcript snapshot approach preserves auditability, avoids circular dependencies, and keeps command handlers side-effect-light while still allowing structured inspection of current conversation state.

---

## D46 — ExecutionPlan and LoopEngine foundation (v4.0.0a16)

**Decision:** Add `core/execution_plan.py` (frozen ExecutionPlan, mutable RunState, strict enums)
and `services/loop_engine.py` (headless background-thread executor with callbacks) as the
foundation for decoupling loop orchestration from the Tkinter UI.

**Rationale:** Gemini cold audit identified that the current procedural UI-driven loop is becoming
a bottleneck for advanced orchestration. The ExecutionPlan/LoopEngine pattern separates the static
plan (what to do) from dynamic runtime state (progress tracking) and provides thread-safe execution
with clean cancellation. Scope was aggressively bounded per the audit: SINGLE, ROUND_ROBIN, MANUAL
routing modes; MaxTurnsRule and ManualHaltRule stop rules only. Hard safety ceiling of 50 turns
regardless of configuration. Branching, cost tracking, compression, and TTS deferred to a17+.


## D47 — LoopEngine runtime bridge with telemetry and bounded fallback routing (v4.0.0a18)

**Decision:** Wire `bridge_auto()` to `LoopEngine` through a new `EngineTurnExecutor` bridge, and extend the engine contract with `TurnExecutionResult` and `TurnMetrics` so telemetry, stop-aware handling, and one-shot fallback routing can be handled without involving Tkinter or the shared UI queue.

**Rationale:** The a16 foundation isolated orchestration state but was not yet on the live execution path. Moving auto-bridge to the engine path establishes a clean control-plane seam. `TurnMetrics` provides observability without binding the engine to the UI, while the bounded fallback policy allows a single conservative recovery hop after a failed turn. Soft cancellation is explicitly modeled as loop-level control rather than as a claim of hard provider abort support.


## D49 — Engine streaming, explicit fallback control, and bounded retry
- Added engine-side streaming callback binding for partial renders.
- Made fallback provider an explicit operator setting instead of implicit starter fallback.
- Added opt-in retry-once policy with retry-before-fallback precedence.


## D49 — Compression scaffolding only in a21

**Date:** 2026-03-27  
**Status:** Accepted

**Decision:** Add `CompressionPolicy` to `ExecutionPlan` in a21, but restrict `LoopEngine` behavior to compression interval detection and logging only. Do not execute a compression provider turn through the standard executor path yet.

**Rationale:** The existing engine/executor path likely commits transcript-visible state through `ConversationService` before the engine can treat a result as an internal-only artifact. Running a background compression turn through that path risks polluting the operator transcript with summary text. a21 therefore lays only the control-plane scaffolding and defers actual compression execution to a later sprint after transcript side effects are isolated.

## D50 — CostService consumes TurnMetrics directly

**Date:** 2026-03-27  
**Status:** Accepted

**Decision:** Introduce `services/cost_service.py` as a consumer of `TurnMetrics` rather than a parallel scalar-argument contract. In a21, fallback estimation uses `TurnMetrics.token_count` as output-token usage only when `estimated_cost_usd` is absent.

**Rationale:** The telemetry seam already exists in `LoopEngine`. Reusing it preserves architecture boundaries and avoids forcing the engine/UI to unpack telemetry into ad hoc arguments. The current schema exposes `token_count` and optional `estimated_cost_usd`, but not distinct input/output counts, so the service must make its limitation explicit until richer telemetry is published.

## D51 — TurnExecutor protocol accepts TurnRequest

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** Replace the `TurnExecutor(Protocol)` signature from `(str, int)` to `(TurnRequest)` where `TurnRequest` is a frozen dataclass carrying `provider`, `turn_number`, `background_turn`, and `purpose`. All executors, mocks, and test fakes updated synchronously.

**Rationale:** The old positional-argument protocol could not carry side-effect control metadata. A structured request object is extensible without breaking the protocol surface in future sprints. Frozen dataclass ensures immutability across the thread boundary.

## D52 — Background turn side-effect isolation across two layers

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** Background turn isolation is enforced at two points:
1. **ConversationService._run_turn** — suppresses `StreamChunkMessage` emissions when `background_turn=True`. The final `ResultMessage` / `StreamDoneMessage` still reaches the bridge queue.
2. **EngineTurnExecutor.__call__** — skips `finalize_stream_turn` / `commit_result_turn` when `background_turn=True`.

**Rationale:** Per Gemini cold audit finding: suppressing only the commit would still leak stream chunks to the UI, causing visual artifacts. Both layers must cooperate. Stream suppression at the service level prevents any Tkinter `on_token` callbacks; commit suppression at the bridge level prevents transcript mutation. The bridge still receives the full payload text for engine-level processing.

## D53 — Background compression failures are non-fatal

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** If a background compression turn fails (either by returning `success=False` or raising an exception), the LoopEngine logs a warning and continues with normal turn dispatch. The run is not halted.

**Rationale:** Compression is an optimization, not a correctness requirement. Halting the entire orchestration loop because a summary request failed would violate the principle of graceful degradation. The operator can observe compression failures in logs.

## D54 — TurnExecutionResult gains payload_text

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** Add `payload_text: str | None = None` to `TurnExecutionResult`. The bridge populates this with the full response text from both normal and background turns.

**Rationale:** For Sprint a23 transcript mutation, the engine needs the compression output text to construct a `TranscriptMutation` command. Without `payload_text`, the engine would have no way to access the background turn's content after the bridge returns. Normal turns also benefit from having the text available for stop-phrase detection and future branching logic (Sprint a24).

## D55 — LoopEngine decoupled from ConversationService via on_mutation_requested

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** The LoopEngine does not import or call ConversationService directly. After a successful background compression turn with non-empty `payload_text`, the engine constructs a `TranscriptMutation` and fires `on_mutation_requested` on `EngineCallbacks`. The subscriber (typically the UI bridge) is responsible for forwarding the mutation to ConversationService and marshalling any UI rerender to the main thread.

**Rationale:** Per operator correction #1 — keep LoopEngine decoupled from ConversationService. The callback pattern matches the existing EngineCallbacks contract where all callbacks are invoked from the engine thread and the UI must marshal via `after()`. This keeps the engine a pure control-plane component with no service-layer dependencies.

## D56 — TranscriptMutation is a frozen dataclass in loop_engine.py

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `TranscriptMutation` is defined alongside `TurnRequest` and `TurnExecutionResult` in `services/loop_engine.py` as a frozen, slotted dataclass with `summary_text`, `preserve_prefix_turns`, `preserve_suffix_turns`, and `reason`. The engine constructs it; the subscriber applies it.

**Rationale:** Co-locating with the engine's public types avoids circular imports and keeps the mutation contract visible at the same abstraction level as the execution contract. Frozen ensures immutability across the thread boundary.

## D57 — TurnMetrics retains token_count; gains granular fields

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `TurnMetrics` gains `input_tokens: int | None`, `output_tokens: int | None`, and `model_id: str | None`, all defaulting to None. `token_count` is retained without deprecation warning in a23 — consumers may migrate at their pace.

**Rationale:** Per operator correction #3. No existing constructor call breaks because all new fields have defaults. CostService now uses granular fields when present and falls back to token_count when not.

## D58 — UsageSnapshot normalization at the bridge layer

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `UsageSnapshot` is a frozen dataclass in `services/engine_bridge.py`. The bridge constructs it from the raw `token_count` available in the worker message queue. Currently only `output_tokens` and `total_tokens` are populated (equal to `token_count`); `input_tokens` remains None until providers surface it.

**Rationale:** Per operator correction #4 — prefer normalization in `EngineTurnExecutor` first. The bridge is the narrowest clean seam because provider adapters currently return raw text + token_count through the queue. When providers gain structured usage metadata, the bridge is the right place to parse and normalize.

## D59 — CostService prefers granular tokens, falls back to token_count

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `CostService.add_turn_metrics()` computes cost from `input_tokens * input_rate + output_tokens * output_rate` when granular fields are available. When `output_tokens` is None, it falls back to `token_count` treated as output-only usage (previous a21 behavior preserved).

**Rationale:** Smooth migration path — existing tests for the fallback behavior continue to pass while new tests verify the granular path.

## D60 — CompressionPolicy extended with preserve fields

**Date:** 2026-03-27  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `CompressionPolicy` gains `preserve_prefix_turns: int = 1` and `preserve_suffix_turns: int = 2` with validation rejecting negative values. The LoopEngine passes these through to `TranscriptMutation`.

**Rationale:** The mutation subscriber needs to know how many turns to protect at each end. Defaults of 1 prefix (system prompt context) and 2 suffix (recent live turns) are conservative for first implementation.

## D61 — BranchCondition is a closed union with operator validation

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `BranchCondition = MetricThresholdCondition | RegexMatchCondition | StructuredFieldCondition`. `MetricThresholdCondition` validates operators against `{"<", "<=", ">", ">=", "=="}`. `StructuredFieldCondition` validates against `{"<", "<=", ">", ">=", "==", "!="}`. Validation occurs in `__post_init__` and raises `ValueError` for unknown operators. Per Gemini architect gate correction #1.

**Rationale:** Early validation prevents runtime surprises. The closed union prevents arbitrary Python predicates from entering the branch evaluation path, keeping routing deterministic and auditable.

## D62 — forced_next_provider cleared on consumption, not in advance()

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `RunState.forced_next_provider` is cleared inside `next_provider()` when consumed, not unconditionally in `advance()`. `advance()` does normal turn-count and participant-index bookkeeping only. Per Gemini architect gate requirement.

**Rationale:** Clearing in `advance()` would lose the override before it's consumed. Clearing in `next_provider()` ensures the forced provider is used exactly once and then round-robin resumes from its canonical position.

## D63 — Branching module is pure functions only

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `services/branching.py` contains `TurnOutcome`, `extract_structured_data()`, `evaluate_condition()`, and `evaluate_branch_rules()` — all pure functions with no side effects. The LoopEngine imports and calls them; they do not import or reference the engine.

**Rationale:** Keeps branching logic testable in isolation. The engine remains the control-plane decision maker; branching is a library of evaluators.

## D64 — 3-step failsafe JSON parser

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `extract_structured_data(text)` tries: (1) `json.loads(text)` on the full string, (2) regex extraction of a fenced ` ```json ... ``` ` block, (3) returns None. Only dict results are accepted (arrays return None). Never raises. Per Gemini architect gate correction #2.

## D65 — Branch evaluation semantics

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `evaluate_branch_rules()` sorts rules by `priority` ascending, evaluates in order, returns `target_provider` of the first matching rule. Respects `source_provider` (None matches any). Returns None on no match. Never raises. Per Gemini architect gate correction #5.

## D66 — Fallback routing unified with forced_next_provider

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** The `forced_provider` local variable in `_run_loop` is eliminated. Both fallback routing and branch evaluation now set `state.forced_next_provider` directly. This is consumed and cleared in `RunState.next_provider()`.

**Rationale:** Single source of truth for routing overrides. Eliminates the dual-path ambiguity between a local variable and a state field.

## D67 — on_mutation_requested wired in ui/app.py

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `on_mutation_requested` callback added to `bridge_auto()` in `ui/app.py`. Handler calls `self._svc.apply_transcript_mutation(...)` then `self._render_transcript()`, both marshalled to the main thread via `self.after(0, _apply)`.

**Rationale:** Closes the a23 wiring gap identified by Gemini audit. The mutation is applied under the ConversationService lock (thread-safe), and UI rerender happens on the Tkinter main thread (thread-correct).

## D68 — consume_turn_slot retained on BranchRule

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `BranchRule.consume_turn_slot: bool = True` retained per Gemini architect correction #4, even though it is not deeply implemented in a24. Future sprints may use it to control whether a branch-forced turn counts against `max_turns`.

## D69 — TranscriptExportService is pure formatting

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `TranscriptExportService.to_markdown()` accepts `Sequence[Turn]` and returns a Markdown string. No Tkinter, no file I/O. The UI layer calls it and handles clipboard or file export separately. Existing `SqliteStore.export_markdown()` (file-dialog based) is retained alongside this new clipboard-friendly service.

**Rationale:** Separating formatting from I/O allows the same service to support clipboard, file, and future export targets (PDF, JSONL) without touching UI code.

## D70 — Export headers derived conservatively from Turn schema

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** Markdown headers use `turn.role.value` as the primary label. Provider context is derived from `turn.speaker` (if it's OPENAI/ANTHROPIC/GEMINI). Plugin name is derived from `turn.plugin_name` for TOOL_RESULT turns. No speculative fields (`visible`, `provider`, `model`) are assumed.

**Rationale:** Per audit correction #2 — the real a24 Turn schema has no `visible`, `provider`, or `model` fields. Headers must be derived from what actually exists.

## D71 — TTSService uses generation-counter interrupt-and-replace

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** Each `speak_text()` call bumps a generation counter and signals the backend to stop. The worker thread discards any job whose generation doesn't match the current counter. No private `queue.Queue` internals (`.mutex`, `.queue`) are mutated. Shutdown uses a `None` sentinel job.

**Rationale:** Per audit correction #4 — mutating private queue internals is fragile and not thread-safe. The generation counter achieves the same interrupt-and-replace semantics cleanly.

## D72 — DummyTTSBackend retained as default

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** `DummyTTSBackend` logs the first 80 characters and sleeps in 0.5s intervals (interruptible via stop event). No external audio dependencies (`pyttsx3`, `gTTS`, etc.) introduced in a25. Real backends are pluggable via the `TTSBackend` protocol.

## D73 — Model Combobox textvariable removed

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6  
**Status:** Accepted

**Decision:** The `textvariable=model_var` parameter was removed from the model Combobox constructor in `ui/app.py`. The Combobox display text is now set exclusively via `combo.set()` (showing display names), while the underlying `model_var` StringVar holds the API model_id and is set via `var.set()` in `_on_model_selected`. This eliminates the bidirectional binding that caused the combo to show raw API strings when `_on_model_selected` wrote the model_id back to the var.

**Rationale:** This was the actual regression — D41 (documented in a10) intended to decouple textvariable from model comboboxes, but the `textvariable` parameter was never actually removed from the constructor call. The fix is minimal (one-line removal) and all existing catalog population, selection handling, and refresh paths continue to work because they already use `combo.set()` and `var.set()` independently.

## D74 — TTSService instantiated with guarded try/except

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.1 patch, three-model converged spec)  
**Status:** Accepted

**Decision:** `TTSService(DummyTTSBackend())` is instantiated in `DualLLMWorkbench.__init__` inside a `try/except` block. On failure, `self._tts_service` is set to `None` and a warning is logged. All TTS UI methods check for `None` before calling service methods.

**Rationale:** Graceful degradation — if TTS construction fails (e.g., threading issue on an exotic platform), the app continues to function with TTS features disabled.

## D75 — TTS cleanup runs first in _shutdown

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.1 patch)  
**Status:** Accepted

**Decision:** `_tts_service.stop()` then `_tts_service.shutdown()` run as the first actions in `_shutdown()`, before `LoopEngine.request_stop()`, `ConversationService.close()`, and `SqliteStore.close()`. Wrapped in try/except to prevent TTS errors from blocking app exit.

**Rationale:** The TTS worker thread should be stopped before other resources are torn down, since a running backend might reference shared state. Prefix positioning ensures the cleanup happens even if downstream teardown raises.

## D76 — Context menu bound to Button-2 and Button-3

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.1 patch)  
**Status:** Accepted

**Decision:** The transcript context menu is bound to both `<Button-3>` (right-click on Windows/Linux) and `<Button-2>` (right-click on macOS). The menu contains Copy Selection, Speak Selection, Speak Last Turn, and Stop Audio.

## D77 — _dispatch_tts_text is the Tk↔TTS boundary

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.1 patch)  
**Status:** Accepted

**Decision:** `_dispatch_tts_text(text: str)` is the single boundary method between the Tk main thread and the TTS background worker. All Tk widget reads (selection, transcript accessor) must complete before calling this method. It guards on blank text and service availability, then calls `TTSService.speak_text()` which is internally threaded and non-blocking.

## D78 — Integration tests guarded with pytest.importorskip

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.1 patch)  
**Status:** Accepted

**Decision:** `tests/test_tts_integration.py` uses `pytest.importorskip("tkinter")` at module level. The 12 tests are skipped in headless CI environments where tkinter is unavailable, and run on desktop environments where it is installed. Tests use `MagicMock` stubs to avoid instantiating the real Tk event loop.

## D79 — OpenAI TTS backend with streaming response

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.2 unified merge)  
**Status:** Accepted

**Decision:** `OpenAITTSBackend` uses `client.audio.speech.with_streaming_response.create()` to stream audio to a temp file, then plays via a platform-native subprocess. The streaming response avoids holding the entire audio payload in memory.

**Rationale:** Large text chunks can produce multi-MB audio. Streaming to disk keeps memory bounded regardless of synthesis length.

## D80 — Cross-platform playback dispatch

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.2 unified merge)  
**Status:** Accepted

**Decision:** `_find_player()` returns a platform-specific command tuple: `afplay` on macOS, PowerShell `MediaPlayer` on Windows, `paplay`/`aplay` on Linux. Returns `None` if no player is found, causing TTS to report unavailable rather than crash.

## D81 — TTS chunking at sentence boundaries

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.2 unified merge)  
**Status:** Accepted

**Decision:** `_split_chunks()` breaks text at 4000 chars, preferring sentence boundaries (`. `, `? `, `! `, `\n`). Each chunk is synthesized and played sequentially with stop-event checks between chunks.

## D82 — TTS cost estimation via character count

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a25.2 unified merge)  
**Status:** Accepted

**Decision:** `TTSSpendEstimate` tracks `input_chars` and estimates `cost_usd_est` using `chars / 1_000_000 * cost_per_million_chars` (default $15/M chars for gpt-4o-mini-tts). `CostService.add_tts_estimate()` aggregates these into session totals.

## D83 — WAV validation for non-Windows, size-only for MP3

**Date:** 2026-03-28  
**Builder:** OpenAI (a25.2 unified merge)  
**Status:** Accepted

**Decision:** `_validate_wav()` strictly checks WAV headers (channels, sample width, frame rate, frame count). `_validate_nonempty_audio_file()` does size-only validation for MP3 and other non-WAV formats. Platform determines which validator is used via `_response_format_for_platform()`.

## D84 — Pure-Python RAM detection without psutil

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a26)  
**Status:** Accepted

**Decision:** `_detect_system_ram()` reads `/proc/meminfo` on Linux, uses `sysctl hw.memsize` on macOS, and calls `GlobalMemoryStatusEx` via ctypes on Windows. Returns total RAM in bytes or `None` on failure. No external dependencies.

**Rationale:** psutil would add a compiled C extension dependency for a single data point. Pure-Python keeps the install simple.

## D85 — HardwareTier enum for tiered UI behavior

**Date:** 2026-03-28  
**Builder:** Claude Opus 4.6 (a26)  
**Status:** Accepted

**Decision:** `HardwareTier` has three values: LOW (≤4 GB), MEDIUM (≤8 GB), HIGH (>8 GB). Tier is computed once at startup from `_detect_system_ram()`. LOW and MEDIUM tiers clamp Spinbox max values for max_tokens and context_turns to prevent OOM on constrained machines.

## D86 — Logging system with rotating file + in-memory ring buffer

**Date:** 2026-03-28  
**Builder:** OpenAI (a25.2 unified merge)  
**Status:** Accepted

**Decision:** `configure_logging()` creates a rotating file handler (5 MB, 3 backups), a stderr handler, and `_InMemoryLogHandler` (5000-line ring buffer). `_RedactingFilter` scrubs API key patterns from all log output. `get_live_log_lines()` returns the ring buffer for the live log window. `export_log_markdown()` dumps to a file.

## D87 — Session cost persistence in SQLite

**Date:** 2026-03-28  
**Builder:** OpenAI (a25.2 unified merge)  
**Status:** Accepted

**Decision:** Schema v3 migration adds `total_tokens`, `total_input_tokens`, `total_output_tokens`, and `total_cost_usd` columns to the sessions table. `_persist_session_usage()` writes accumulated values after each turn and at shutdown.

## D88 — Live log window with auto-refresh

**Date:** 2026-03-28  
**Builder:** OpenAI (a25.2 unified merge)  
**Status:** Accepted

**Decision:** `Help → Live Log` opens a Toplevel with a ScrolledText widget. Contents refresh every 750ms from the in-memory ring buffer via `self.after(750, _refresh)`. Window closing cancels the refresh job. Only one instance is allowed at a time.

## D89 — Release metadata normalization and version consistency tests

**Date:** 2026-03-28  
**Builder:** OpenAI (v4.5.1)  
**Status:** Accepted

**Decision:** All version markers (pyproject.toml, `__init__.py`, `core/types.py APP_VERSION`) are normalized to a single source. `test_version_metadata.py` enforces consistency: `APP_VERSION == f"v{pyproject_version}"` and `__init__.__version__ == pyproject_version`. Evergreen doc headers (ARCHITECTURE.md, SECURITY.md) are de-versioned to reduce future drift.

## D90 — Windows TTS switched from WAV/SoundPlayer to MP3/MediaPlayer

**Date:** 2026-03-28  
**Builder:** OpenAI (v4.5.2)  
**Status:** Accepted

**Decision:** On `sys.platform == "win32"`, OpenAI TTS requests `response_format="mp3"` and plays via PowerShell `System.Windows.Media.MediaPlayer` instead of `SoundPlayer` (which is WAV-only). Non-Windows platforms continue using WAV + native player. `_response_format_for_platform()` and `_temp_suffix_for_response_format()` centralize the selection.

## D91 — Dynamic prompt variable resolution at dispatch time

**Date:** 2026-03-28  
**Builder:** OpenAI (v4.6.0)  
**Status:** Accepted

**Decision:** `core/templating.py` provides `resolve_prompt_variables()` which replaces `{{date}}`, `{{time}}`, `{{os}}`, `{{clipboard}}` tags in prompt text. Resolution occurs in `resolve_prompt_config_for_request()` against a per-request config copy, so UI fields never mutate visually. Unknown tags pass through unchanged.

## D92 — Clipboard snapshot for thread-safe template resolution

**Date:** 2026-03-28  
**Builder:** OpenAI (v4.6.0)  
**Status:** Accepted

**Decision:** `_refresh_clipboard_text_cache()` on the Tk main thread captures the current clipboard contents. The snapshot is passed to `resolve_prompt_variables(clipboard_text=...)` so background worker threads never call `clipboard_get()` off the UI thread. Empty or non-text clipboard resolves to `[Clipboard Empty]`.

## D93 — Settings dialog: Base Prompts tab first

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.1)  
**Status:** Accepted

**Decision:** Settings dialog tabs reordered: Base Prompts first, API Keys second. Rationale: prompts are edited far more frequently than keys during normal operation.

## D94 — Settings dialog: Apply / Done / Cancel footer

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.1)  
**Status:** Accepted

**Decision:** Replaced single "Apply & Save" button with three-button footer: Apply (saves config, dialog stays open), Done (saves config, closes dialog), Cancel (discards, closes). Allows iterating on settings without reopening the dialog.

## D95 — core/templating.py decoupled from tkinter

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.1)  
**Status:** Accepted

**Decision:** `core/templating.py` no longer imports tkinter at module level. `root_window` parameter typed as `Any` (duck-typed: any object with `clipboard_get()`). Catches broad `Exception` instead of `tk.TclError`. Enables headless/CI usage and eliminates the import-time hard dependency that broke `engine_bridge` and all its downstream tests.

## D96 — Explicit per-provider replace() in resolve_prompt_config_for_request

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.1)  
**Status:** Accepted

**Decision:** `resolve_prompt_config_for_request` uses explicit `if provider_name == ProviderName.OPENAI: return replace(cfg, ..., openai_system_prompt=...)` branches instead of `**{field_name: value}` dict unpacking. Fixes 7 mypy `arg-type` errors while preserving identical runtime behavior.

## D97 — Clipboard poll removed from main event loop

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.1)  
**Status:** Accepted

**Decision:** `_refresh_clipboard_text_cache()` removed from `_process_queue()` (100ms poll loop). Clipboard snapshot is now demand-driven: refreshed only in `_start_turn()` and `bridge_auto()` immediately before dispatch. Eliminates ~600 unnecessary Tk clipboard IPC calls per minute of idle time.

## D98 — Append-only transcript rendering fast path

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.1)  
**Status:** Accepted

**Decision:** `_render_transcript()` now accepts `full_rebuild: bool = False`. Default path: when existing widget content is a prefix of the current transcript, only new turns are appended to the ScrolledText. Full delete-and-rebuild is triggered by `full_rebuild=True` on session switch, clear, delete, and transcript mutation. The fast path compares `speak_text` of existing ranges against the current transcript to detect prefix validity.

## D99 — Session list fingerprint avoids redundant rebuilds

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.1)  
**Status:** Accepted

**Decision:** `_refresh_session_list()` now computes a fingerprint (`tuple[tuple[id, name], ...]`) from the sessions list. If the fingerprint matches the previous call, the Listbox rebuild and SQLite query are skipped. `force=True` parameter overrides the check when a rebuild is known to be needed.


## D100 — OpenAI model cache upgraded to preserve API metadata

**Date:** 2026-03-29  
**Builder:** OpenAI GPT-5.4 (v4.6.2)  
**Status:** Accepted

**Decision:** OpenAI model-cache entries now persist the model metadata returned by the Models API (`id`, `object`, `created`, `owned_by`) instead of a flat list of strings. Cache schema bumped to v2, while schema v1 remains readable for backward compatibility.

## D101 — OpenAI dropdown filtering is conservative and adapter-oriented

**Date:** 2026-03-29  
**Builder:** OpenAI GPT-5.4 (v4.6.2)  
**Status:** Accepted

**Decision:** ATTICUS filters OpenAI live and cached catalogs to exclude obvious non-chat families (audio, realtime, image, TTS, transcribe, deep-research, etc.) before they reach the UI dropdown, because the Models API does not expose a direct chat-completions capability flag. The filter is conservative and aligned to the current chat-completions adapter.

## D102 — Gemini contents payload now uses structured conversation history

**Date:** 2026-03-29  
**Builder:** OpenAI GPT-5.4 (v4.6.2)  
**Status:** Accepted

**Decision:** Gemini no longer receives the Atticus bridge envelope string as `contents`. The provider now maps transcript turns into structured Gemini content messages and appends the shared objective as the final user message.

## D103 — Gemini system instructions separated from conversation contents

**Date:** 2026-03-29  
**Builder:** OpenAI GPT-5.4 (v4.6.2)  
**Status:** Accepted

**Decision:** Gemini system instructions are now passed only via `GenerateContentConfig(system_instruction=...)`. This isolates orchestration policy from user-visible conversation history and reduces leaked envelope tags and duplicate prompt blocks.

## D104 — chatgpt- prefix moved from excluded to chat prefixes

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.3)  
**Status:** Accepted

**Decision:** `chatgpt-` removed from `_OPENAI_EXCLUDED_PREFIXES` and added to `_OPENAI_CHAT_PREFIXES`. This ensures `chatgpt-4o-latest` and any future `chatgpt-` chat models are discoverable in the model dropdown and routable by the bridge.

**Rationale:** Gemini cold audit (REVIEW-01) identified that the v4.6.2 filter unconditionally dropped all `chatgpt-` prefixed models, which inadvertently blocked a valid OpenAI chat completion endpoint. The positive chat prefix list is the correct filter mechanism.

## D105 — ConversationService._busy guarded by self._lock

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.3)  
**Status:** Accepted

**Decision:** All reads and writes of `_busy` in `ConversationService` now execute under `self._lock`: the `busy` property read, the check-and-set in `request_turn()`, the reset in `close()`, and the finally clause in `_run_turn()`. `_stop_event.clear()` is called outside the lock since it has its own thread safety.

**Rationale:** `_busy` was read and written from both the main thread and the worker thread without lock protection. While CPython's GIL makes simple boolean assignment atomic in practice, the pattern was a formal data race. Free-threading builds (PEP 703) would expose it as a real bug.

## D106 — TTS status is callback-only, no duplicate _set_status

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.3)  
**Status:** Accepted

**Decision:** Removed direct `_set_status("Audio queued…")` from `_dispatch_tts_text()` and `_set_status("Audio stopped.")` from `_stop_tts()`. The TTSService callback pipeline (`_emit_event` → `_queue_tts_event` → `_on_tts_event` → `_set_status`) is now the single source of status truth for all TTS lifecycle states.

**Rationale:** Both methods were firing status twice per event — once via the callback pipeline and once directly. Confirmed in operator runtime logs showing doubled "Audio queued…" and "Audio stopped." lines.

## D107 — Provider input token reporting via _last_input_tokens

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.3)  
**Status:** Accepted

**Decision:** `BaseProvider` gains `_last_input_tokens: int | None`, set to `None` in `__init__`. Each provider's `generate()` and `generate_stream()` methods populate this attribute from SDK response metadata: `usage.prompt_tokens` (OpenAI), `usage.input_tokens` (Anthropic), `usage_metadata.prompt_token_count` (Gemini). The value persists until the next call.

**Rationale:** Considered changing the `generate()` return type to include a `UsageSnapshot`, but this would break every provider, every test fake, and every call site simultaneously. The attribute-based approach is backward-compatible: existing fakes that don't set `_last_input_tokens` inherit `None` from `BaseProvider.__init__`, which the downstream code handles gracefully.

## D108 — Input tokens flow through queue messages to CostService

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.3)  
**Status:** Accepted

**Decision:** `ResultMessage` and `StreamDoneMessage` TypedDicts gain `input_token_count: NotRequired[int]`. `_run_turn()` reads `client._last_input_tokens` after provider calls and includes it in the message when non-None. `EngineTurnExecutor` reads `payload.get("input_token_count")` and populates `UsageSnapshot(input_tokens=...)`. The manual-turn path in `ui/app.py` does the same. `CostService` already computes `(input * rate) + (output * rate)` — it now receives real input token counts instead of zeros.

**Rationale:** This completes the telemetry pipeline: provider SDK → `_last_input_tokens` → queue message → bridge/UI → `TurnMetrics.input_tokens` → `CostService`. Cost tracking is now accurate for all providers that report usage metadata.

## D109 — TTS producer-consumer pipeline with RAM buffer queue

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.4), from Gemini proposal  
**Status:** Accepted

**Decision:** `OpenAITTSBackend.speak()` now uses a producer-consumer pipeline. A background `_fetch_worker` thread calls the OpenAI TTS API for each chunk and puts raw `bytes` payloads into a `queue.Queue`. The TTS worker thread (consumer) reads bytes from the queue, writes just-in-time temp files, plays them via platform subprocess, and cleans up. The old sequential `_speak_single_chunk()` method is replaced.

**Rationale:** The sequential pattern blocked playback until each chunk's API call completed. The pipeline allows the fetcher to download chunk N+1 while chunk N is playing, reducing inter-chunk gaps to near zero. TTFB is further improved by dynamic first-chunk sizing (D110).

**Deviations from Gemini proposal:** (1) Removed `finally: self._stop_event.set()` which poisoned the stop event on clean completion. (2) Added missing `set_event_callback()` method (D111). (3) "playing" event fires once on first chunk, not per chunk. (4) Consumer loop uses `get(timeout=0.1)` instead of blocking `get()` to stay responsive to stop events.

## D110 — Dynamic first-chunk sizing for fast TTFB

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.4), from Gemini proposal  
**Status:** Accepted

**Decision:** `_split_chunks()` now accepts `first_max` (default 150 chars) and `normal_max` (default 3000 chars) parameters. The first chunk is sized at 150 characters to get audio playing within 1-2 seconds. Subsequent chunks use 3000 characters (reduced from 4000). Sentence-boundary splitting is preserved for both sizes.

**Rationale:** A 4000-char first chunk could take 3-5 seconds to synthesize. A 150-char first chunk synthesizes in <1 second, giving the perception of instant response while subsequent chunks are fetched in the background.

## D111 — OpenAITTSBackend gains set_event_callback (BUG-06 root cause)

**Date:** 2026-03-29  
**Builder:** Claude Opus 4.6 (v4.6.4)  
**Status:** Accepted

**Decision:** Added `set_event_callback(self, callback)` method to `OpenAITTSBackend`, matching the existing method on `DummyTTSBackend`. This was the root cause of BUG-06: `TTSService.set_callback()` uses `getattr(backend, "set_event_callback", None)` to wire the callback, which returned `None` for `OpenAITTSBackend` because the method was missing. The "playing" event was emitted into `self._event_callback` which was initialized to `None` and never updated — so all status events from the OpenAI backend were silently dropped.

**Impact:** Windows TTS playback may have been working the entire time. The operator's runtime logs showed no "Playing" transition because the status callback was never connected, not because playback failed.

## D112 — TTS subsequent chunk size reduced from 3000 to 800

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.5), from ChatGPT proposal  
**Status:** Accepted

**Decision:** `TTS_MAX_CHUNK_CHARS` reduced from 3000 to 800. With the v4.6.4 producer-consumer pipeline, a 3000-char second chunk took 3-5 seconds to synthesize via the OpenAI TTS API — longer than the 150-char opener's playback duration (~2-3 seconds). At 800 chars, chunk 2 synthesizes in ~1-1.5 seconds, which the background fetcher can have buffered before the opener finishes playing.

**Trade-off:** More API calls per speech request (a 4000-char text now makes ~6 chunks instead of ~2), but each call is faster and the pipeline keeps the RAM queue fed ahead of playback. The cost is identical (OpenAI TTS pricing is per character, not per call).

## D113 — TTS cost persistence via schema migration v4

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.5), from ChatGPT proposal (approach corrected)  
**Status:** Accepted

**Decision:** Schema migration v4 adds `total_tts_cost_usd REAL` and `total_tts_input_tokens INTEGER` columns to the `sessions` table. `SqliteStore.update_session_usage()` gains `total_tts_cost_usd` and `total_tts_input_tokens` keyword arguments. `SessionInfo` gains matching fields. TTS cost is persisted alongside LLM cost on every turn completion and at shutdown, and restored on session load.

**Deviation from ChatGPT proposal:** ChatGPT proposed a `session_tts_usage` sidecar table created via raw `CREATE TABLE IF NOT EXISTS` in `open()`. This bypassed the migration system (D87). The correct approach is a migration function registered in `_MIGRATIONS`, maintaining the append-only migration pattern.

**Restore logic:** `_restore_cost_state()` deducts `total_tts_cost_usd` from the DB's `total_cost_usd` to recover the LLM-only cost, then restores TTS cost separately. This prevents double-counting because `grand_total_cost_usd` includes both LLM and TTS costs.

## D114 — TTS 5-minute speech buffer limit

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.6)  
**Status:** Accepted

**Decision:** Add `TTS_MAX_SPEECH_CHARS = 4_500` constant (~5 min at 150 wpm, ~6 chars/word). A new `_truncate_to_speech_limit()` function truncates from the front (keeping the most recent content), breaking at paragraph, sentence, or word boundaries. Enforcement is in `TTSService.speak_text()` — protects all callers regardless of origin.

**Rationale:** Without a cap, "Speak transcript" on a long conversation sends the entire transcript to the OpenAI TTS API. This is expensive, takes minutes to stream, and is rarely the intended behavior. A 5-minute buffer captures the most recent context which is almost always what the operator wants to hear.

**UI feedback:** When truncation fires, a `TTSEvent(status="queued", message=...)` is emitted and the status bar shows the truncation notice. The "queued" status map in `_on_tts_event` now uses `event.message or "Audio queued…"` to surface this.

## D115 — UI god-class reduction: provider and objective panels extracted to SettingsDialog (DEBT-01)

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.7)  
**Status:** Accepted

**Decision:** Extract `_build_provider_panel` and `_build_objective_panel` from `ui/app.py` into `ui/settings_dialog.py` as "Providers" and "Objective & Runtime" tabs. Widgets bind directly to the parent app's Tk variables (no draft-state indirection). Widget references (`_model_combos`, `_sampling_scales`, `_model_source_labels`, `_sampling_enable_checks`) are stored on the parent so existing helper methods (`_refresh_model_capability_state`, `_apply_single_catalog_result`, `_on_model_selected`, `_populate_model_combo`) work unchanged. On dialog close, widget dicts are cleared so helpers guard correctly.

**ChatGPT v4.6.7 proposal rejected:** The proposal had 3 P0 issues (migration bypass via raw DDL — a repeat of the D113 violation; incomplete/non-compilable code with stub comments; `get_log_queue()` import of a function that doesn't exist) plus a P1 grid collision and P2 telemetry-in-UI-layer. Telemetry and diagnostics UI were descoped to a future sprint per operator direction.

**Net result:** `app.py` 2401 → 2246 lines (−155). `settings_dialog.py` 348 → 544 lines (+196). Sampling guards moved to `__init__` and all widget-touching helpers guarded against empty dicts. Main window layout simplified: cost panel only in the top row, sidebar + transcript + input unchanged.

**DEBT-01 status:** CLEARED for the provider and objective panels (the specific scope of DEBT-01). Remaining app.py bulk (~2,250 lines) is transcript, message routing, cost dashboard, session management — legitimate main-window responsibilities. Further decomposition is optional and not gated.

## D116 — Prompt Library & Variables UX polish

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.8)  
**Status:** Accepted

**Decision:** Add a `[?] Variables` / `[?] Supported Variables` button to the "Objective & Runtime" and "Base Prompts" tabs in `SettingsDialog`. Clicking it opens a read-only `tk.Toplevel` listing the four supported template tags from `core/templating.py`: `{{date}}`, `{{time}}`, `{{os}}`, `{{clipboard}}`. One-line description per tag. Unrecognized tags pass through unchanged.

**Rationale:** The templating system (D-era) was invisible to the operator. Without reading source code there was no way to discover which variables could be used in objectives and base prompts. This is a zero-risk UI-only change — no modifications to `core/`, `services/`, or `persistence/`.

**Implementation:** A single reusable `_show_variables_help()` method on `SettingsDialog`. The tag list is hardcoded from the `replacements` dict in `core/templating.py` — if tags are added there, this dialog must be updated to match. The help window is positioned centered over the settings dialog.

## D117 — ExecutionPlan routing mode configurable via UI

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.9)  
**Status:** Accepted

**Decision:** Add `routing_mode` field to `AppConfig` (default `"round_robin"`), wire through `config_to_storable_dict`, `config_from_dict`, `ViewConfigInput`, and `build_config`. Add `routing_mode_var` Tk variable to `DualLLMWorkbench`. Replace the hardcoded `RoutingMode.ROUND_ROBIN` in `bridge_auto()` with `RoutingMode(cfg.routing_mode)` (with fallback on ValueError). Add a "Routing mode" combobox to the SettingsDialog "Objective & Runtime" tab with description labels for each mode.

**Rationale:** `bridge_auto` previously hardcoded `RoutingMode.ROUND_ROBIN`, making the other two modes (`single`, `manual`) inaccessible from the UI. The ExecutionPlan already supported all three modes at the engine layer — the missing link was config persistence and a UI control.

**Scope:** The `branch_rules` parameter on ExecutionPlan remains unwired. It has no AppConfig backing, no persistence, and no runtime consumers beyond the engine's unused `_evaluate_branch_rules` stub. Adding UI for it would require inventing schema/persistence plumbing — deferred until the engine actually consumes branch rules.

**ChatGPT v4.6.9 handoff corrections:** ChatGPT claimed a stale TTS test was failing (`test_dispatch_tts_text_calls_speak_text`). Verified: the test passes — 548/548. ChatGPT hallucinated the failure. No test repair was needed.

## D118 — Stale TTS integration test reconciled (cross-environment flake)

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.10)  
**Status:** Accepted

**Decision:** Remove the `wb._set_status.assert_called()` assertion from `test_dispatch_tts_text_calls_speak_text` in `tests/test_tts_integration.py`. The assertion was stale: `_dispatch_tts_text()` does NOT call `_set_status` on the happy path (it only fires on the error path when TTS is unavailable). Status updates are delivered asynchronously via `TTSEvent` callbacks since D109-D111.

**Root cause of cross-environment discrepancy:** The entire `test_tts_integration.py` file is gated by `pytest.importorskip("tkinter")`. On headless Linux (CI, containers), the file is skipped — the stale assertion is never exercised. On desktop environments with tkinter available (Windows/macOS), the file runs and the assertion fails. This is why the v4.6.9 builder (Claude, headless) reported green gates while another builder (ChatGPT, desktop) reported failure on the same SHA.

**Fix:** One-line removal. The test now asserts only that `speak_text` is invoked — the correct contract for the happy path.

## D119 — Cost ribbon: compact single-row layout replaces bulky panel

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.11)  
**Status:** Accepted

**Decision:** Replace the multi-row `_build_cost_panel` (LabelFrame with hero block, progress bars, and note area) with a compact single-row dark ribbon showing SESSION total, last-turn cost, input tokens, and output tokens inline. Remove `cost_note_var`, `cost_input_share_var`, and `cost_output_share_var` from `_init_vars`. Clean `_refresh_cost_dashboard()` to remove all references to removed variables and progress-bar share math. TTS cost is now appended to the session total string when non-zero.

**Rationale:** The old cost panel consumed significant vertical space above the transcript. The transcript is the primary work surface — it should dominate the window. The progress bars and note text were low-value compared to the space they consumed.

**Scope:** UI-only. `_build_cost_panel`, `_init_vars`, `_refresh_cost_dashboard` in `ui/app.py`. No changes to cost calculation semantics, persistence, services, or core.

## D120 — Tech debt eradication sprint: DEBT-03, DEBT-05, DEBT-07, DEBT-02 (partial)

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.12)  
**Status:** Accepted

**Decision:** Feature-freeze sprint to clear four tech debt items.

### DEBT-03 — CodeRunnerPlugin hardened (CLEARED)
- Subprocess now runs with `-I` (isolated) interpreter flag, ignoring PYTHON* env vars and user site-packages.
- Environment scrubbed: only `PATH` + `LANG` forwarded; all API keys and host env stripped.
- Ephemeral `TemporaryDirectory` as subprocess `cwd` — script file lives inside, cleaned in `finally`.
- Added `OSError` catch for file-write/launch failures separate from the broad SDK-boundary catch.
- Added `log.exception` to the remaining broad catch.
- Module docstring updated to reflect hardened posture. Still NOT a sandbox (no network/fs isolation).

### DEBT-05 — AppConfig + ProviderConfig frozen (PARTIAL)
- Both `AppConfig` and `ProviderConfig` are now `frozen=True, slots=True`.
- `__post_init__` validation on `ProviderConfig` continues to work with frozen.
- Three direct mutation sites in `viewmodel.py` (`apply_pack`, `on_session_created`, `on_session_loaded`) converted to `dataclasses.replace()`.
- One test (`test_active_pack_name_none_returns_custom`) updated to use `replace()`.
- **Known escape hatches:** List-typed fields (`active_plugins`, `active_memory_cells`, `enabled_providers`, `participant_order`) are mutable containers inside a frozen dataclass. Frozen prevents reassignment but not in-place `.append()`/`.clear()`. Full deep-immutability (tuple conversion) deferred to avoid broad refactor.

### DEBT-07 — Gemini import guard (CLEARED)
- Added `TYPE_CHECKING` import path so `mypy` sees real types for `genai`, `genai_types`, `_GeminiConfig`.
- Runtime path unchanged: `try/except ImportError` with `_GENAI_AVAILABLE` flag.
- `_GENAI_AVAILABLE` annotated at module level for both paths.
- Preserved `google.genai` SDK — no package migration.

### DEBT-02 — Targeted exception sweep (PARTIAL)
Narrowed 14 broad `except Exception` catches to specific types:
- **SQLite paths** (`sqlite_store.py`, `migrations.py`): `sqlite3.Error` (4 sites)
- **File I/O** (`config_store.py`, `ui/app.py`): `OSError | ValueError` (3 sites)
- **UI teardown** (`ui/app.py`): `tk.TclError` (3 sites)
- **Env diagnostics**: `ImportError | AttributeError` (1 site)
- **Engine bridge**: `ValueError | AttributeError` (1 site)
- **CodeRunnerPlugin**: `OSError` added alongside broad catch (1 site)
- **Config read**: `OSError | ValueError` (1 site)

Annotated 14 remaining broad catches with justification comments:
- SDK boundaries: keyring (2), TTS backend (2), provider SDK (6+)
- Safety-nets: logging handler (1), template resolver (1), branching eval (2), shutdown (1)
- Platform: ctypes RAM detection (1), Tkinter clipboard (2)
- No silent `pass` or `return` without justification comment.

~44 original sites → 14 narrowed, ~16 annotated as justified, remainder in provider/TTS/loop-engine code untouched (SDK boundaries with existing `log.exception` or `log.error`).

## D121 — Observability & Logging Uplift

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.13)  
**Status:** Accepted

**Decision:** Observability sprint under strict feature freeze. Three targets addressed.

### Target 1 — Global exception bridges (DONE)

- **Tkinter bridge:** Overrode `report_callback_exception()` on `DualLLMWorkbench` to route Tkinter callback exceptions into `log.exception()` instead of dumping to stderr.
- **System bridge:** `sys.excepthook` set to `_sys_excepthook()` in `core/logging_config.py`. Captures unhandled main-thread exceptions into the application logger. KeyboardInterrupt is re-raised via `sys.__excepthook__`.
- **Thread bridge:** `threading.excepthook` set to `_threading_excepthook()`. Captures unhandled worker-thread exceptions with thread name context.
- All bridges installed via `install_exception_bridges()`, called once at startup after `configure_logging()`.

### Target 2 — Structured log memory (DONE)

- Introduced `LogEntry(frozen=True, slots=True)` dataclass with `level: int` and `formatted_text: str`.
- `_InMemoryLogHandler` now stores `LogEntry` objects in `_LIVE_LOG_ENTRIES` (renamed from `_LIVE_LOG_LINES`).
- New `get_live_log_entries(*, min_level, limit)` function for level-filtered access.
- `get_live_log_lines()` preserved as backward-compatible wrapper (returns `list[str]`).
- `export_log_markdown()` unchanged — accepts `list[str]`.

### Target 3 — Live Log window filtering & export policy (DONE)

- Added filter bar (row 1) with four `ttk.Checkbutton` checkboxes: Debug (off), Info (on), Warning (on), Error (on).
- `_get_filtered_log_lines()` method builds the filtered view from `get_live_log_entries()` based on active checkboxes. CRITICAL level included with Error checkbox.
- `_refresh_live_log_window()` now uses filtered lines.
- **Copy/Export policy:** Both "Copy to Clipboard" and "Export Log to Markdown" operate on the **currently visible filtered view** only. All entries remain in memory regardless of filter state.
- Status bar shows line count on copy/export.
- Window layout updated: row 0 = toolbar, row 1 = filter bar, row 2 = log text (weight=1).

### Test changes

- `test_in_memory_log_handler_captures_formatted_lines` → `test_in_memory_log_handler_captures_structured_entries` — asserts both `.level` and `.formatted_text`, plus backward-compat `get_live_log_lines()`.
- New `test_get_live_log_entries_filters_by_level` — verifies level filtering with 4 entries at DEBUG/INFO/WARNING/ERROR.
- Total: 549 passed, 1 skipped.

## D122 — Phase 1: Immutable Data Contracts + Headless WorkerSession

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.14)  
**Status:** Accepted  
**Auditor constraint source:** Gemini cold audit (ChatGPT relay)

**Decision:** Implement Phase 1 of the Parent-Controlled Worker Session architecture refactor. This phase establishes passive immutable data contracts and a strictly headless WorkerSession state machine with a stubbed execution loop. No existing production files modified (version bumps excepted).

### New files

| File | Purpose |
|------|---------|
| `core/events.py` | `SessionEvent` frozen dataclass + 6 event type constants (SESSION_STARTED, STATUS_CHANGED, OUTPUT_CHUNK, INSTRUCTION_RECEIVED, COMPLETED, ERROR_RAISED) |
| `core/work_chunk.py` | `WorkChunk` frozen dataclass — bounded task descriptor |
| `core/profiles.py` | `MissionProfile` frozen dataclass — execution profile snapshot (NO live AppConfig reference) |
| `core/results.py` | `MissionResult` frozen dataclass — immutable terminal result snapshot |
| `core/session.py` | `SessionState` StrEnum (11 states) + `WorkerSession` state machine |
| `tests/test_worker_session.py` | 23 tests covering all 10 acceptance conditions |

### WorkerSession state machine

```
CREATED → STARTING → RUNNING → COMPLETING → COMPLETED
                       ↓
                INTERRUPT_REQUESTED → PAUSED_FOR_OPERATOR
                       ↓                    ↓
                    RESUMING → RUNNING    CANCELLED → DISCARDED
                                           (cancel_and_discard)
Any state → FAILED (on unhandled error)
```

### Public API

- `start()` — launches daemon thread (once, from CREATED)
- `request_interrupt()` — cooperative pause at next safe boundary
- `send_instruction(text)` — resumes a paused session
- `cancel_and_discard()` — terminates into DISCARDED
- `drain_events()` — returns queued SessionEvents without blocking
- `get_result()` — returns terminal MissionResult or None

### Hard constraints enforced

1. AppConfig is frozen — not mutated
2. MissionProfile stores only extracted primitives — no live config reference
3. WorkerSession is strictly headless — no Tkinter imports, no UI callbacks
4. All new contracts use `@dataclass(frozen=True, slots=True)`
5. Immutable collections (tuple) in snapshot structures
6. `_run()` is a stubbed simulation loop — does NOT call providers
7. No modifications to `ui/app.py`, no `ui/worker_window.py`, no `providers/*` changes
8. Cooperative interruption via threading.Event flags, not hard-kill
9. Event payloads are serializable primitives only

### What this does NOT do (explicit exclusions)

- No child window UI (Phase 2)
- No provider streaming integration (Phase 3)
- No `CooperativeInterrupt` exception seam (Phase 3)
- No `_dispatch_prompt()` rewiring
- No `services/loop_engine.py` extraction
- No `core/kernel.py`

## D123 — Phase 2: Worker Window View

**Date:** 2026-03-30  
**Builder:** Claude Opus 4.6 (v4.6.15)  
**Status:** Accepted  
**Auditor constraint source:** Gemini cold audit (ChatGPT relay)

**Decision:** Implement Phase 2 of the Parent-Controlled Worker Session architecture refactor. This phase builds the visual console (`ui/worker_window.py`) as a thin `tk.Toplevel` view over the headless `WorkerSession` from Phase 1. The window is a passive view and command dispatcher — it owns no business logic, never imports providers, and never writes to threads directly.

### New files

| File | Purpose |
|------|---------|
| `ui/worker_window.py` | `WorkerWindow(tk.Toplevel)` — passive view + command dispatcher over `WorkerSession` |
| `tests/test_worker_window.py` | 15 headless-safe tests (skipped on environments without tkinter display) |

### WorkerWindow layout

- **Top bar (row 0):** chunk title (bold), session state label (color-coded), provider/model, elapsed time
- **Transcript (row 1):** read-only `ScrolledText` — temporarily switches to editable state for appends, then restores disabled
- **Controls (row 2):** multiline instruction entry + 3 buttons: Interrupt, Send As Is, Cancel & Discard

### Event polling

- `self.after(100, self._poll_events)` — standard Tkinter queue polling, no event bus
- `_poll_events()` calls `session.drain_events()` and dispatches by event type
- Handled events: OUTPUT_CHUNK, STATUS_CHANGED, SESSION_STARTED, INSTRUCTION_RECEIVED, COMPLETED, ERROR_RAISED
- Button states synced after each poll cycle: Interrupt only when RUNNING, Send only when PAUSED_FOR_OPERATOR, Cancel disabled when terminal

### Elapsed timer

- `self.after(1000, self._update_elapsed)` — lightweight Tk-based timer, no threads
- Stops updating once session reaches a terminal state

### Close policy

- **Active session** (STARTING, RUNNING, INTERRUPT_REQUESTED, PAUSED_FOR_OPERATOR, RESUMING, COMPLETING): custom modal `tk.Toplevel` dialog with three actions:
  - Cancel & Discard (primary / focused) — stops session, closes window
  - Detach — closes window, session continues in background
  - Return — dismisses dialog, stays in window
- **Terminal session** (COMPLETED, DISCARDED, FAILED): closes immediately
- Implementation uses a custom modal dialog per Gemini audit guidance — NOT `tkinter.messagebox`

### Hard constraints enforced

1. No modifications to `ui/app.py` — window is NOT wired into the parent yet
2. No provider imports in `ui/worker_window.py`
3. No `services/loop_engine.py` changes
4. No `core/kernel.py`
5. Window never invokes providers directly
6. All widget writes on Tk main thread via after() callbacks only

### Test approach

- Withdrawn Tk root, direct `_poll_events()` calls, no interactive UI automation
- Tests gated by `pytest.importorskip("tkinter")` — cleanly skipped on headless CI
- Covers: instantiation, event polling (output/status/error), command dispatch (interrupt/send/cancel), button states, elapsed timer, close policy (terminal close), active states set, no-provider-imports assertion

## D124 — Hotfix: SettingsDialog runtime regressions

**Date:** 2026-03-31  
**Builder:** Claude Opus 4.6 (v4.6.15a)  
**Status:** Accepted  
**Auditor:** Gemini (diagnosed from live log telemetry)

**Decision:** Surgical hotfix for two runtime regressions in `ui/settings_dialog.py` introduced by the v4.6.12 `frozen=True` migration (D120). These were not caught by the existing test suite because no tests exercised the SettingsDialog apply/close path.

### Fix 1 — FrozenInstanceError on participant_order

**Root cause:** `_apply()` at line 415 directly assigned to `self._parent._vm.config.participant_order`. Since D120 made `AppConfig` frozen, this raises `FrozenInstanceError` on every Apply/Done action.

**Fix:** Replace direct assignment with `dataclasses.replace()`:
```python
self._parent._vm.config = replace(
    self._parent._vm.config,
    participant_order=self._get_order_list(),
)
```

### Fix 2 — TypeError on routing mode change

**Root cause:** `_on_routing_selected(_event: object = None)` was registered via `trace_add("write", ...)`, but Tkinter traces pass 3 positional arguments `(name, index, mode)`. The single-parameter signature rejected the extra args.

**Fix:** Change signature to `_on_routing_selected(*args: object)`.

### Regression tests added

- `test_settings_regression.py`: 6 tests
  - `test_direct_assignment_raises_frozen_error` — confirms AppConfig rejects direct mutation
  - `test_replace_updates_participant_order` — confirms replace() works
  - `test_replace_preserves_other_fields` — confirms replace() doesn't clobber
  - `test_callback_with_zero_args` — confirms *args works with no args
  - `test_callback_with_three_tk_trace_args` — confirms *args works with Tk trace args
  - `test_old_signature_would_fail_with_three_args` — demonstrates the pre-fix failure

### Process note

These regressions were invisible to the gate suite because the SettingsDialog requires a live Tkinter display. The bugs only surfaced in Jake's runtime live log. The D120 frozen migration should have audited all mutation sites in `ui/settings_dialog.py` — this was a gap in the original sweep.

## D125 — Phase 3 Narrowed: Real Provider-Backed WorkerSession + Parent Launch Wiring

**Date:** 2026-03-31  
**Builder:** Claude Opus 4.6 (v4.6.16)  
**Status:** Accepted  
**Auditor:** Gemini (dispatch prompt locked before build)

**Decision:** Implement the narrowed Phase 3 dispatch — transition the WorkerSession from a stub loop to a real provider-backed execution path, with minimal parent wiring to launch the session-owned workflow from `ui/app.py`.

### Architecture

**SessionTurnExecutor protocol** (`core/session_executor.py`):
- Pure protocol + frozen `SessionTurnResult` dataclass in the core layer
- No provider imports — the contract is headless and testable in isolation
- Accepts system_prompt, transcript_context, objective, and an optional streaming `on_chunk` callback

**ProviderTurnAdapter** (`services/session_turn_adapter.py`):
- Concrete executor wrapping existing `create_provider()`, `compile_system_prompt()`, and `BaseProvider.generate/generate_stream()`
- Snapshot-based — all config values captured at construction time
- Creates a fresh provider client per call (no cross-thread SDK reuse)
- Thread-safe — called synchronously from the WorkerSession background thread

**WorkerSession dual-path `_run()`** (`core/session.py`):
- `_run()` dispatches to `_run_real()` when an executor is injected, or `_run_stub()` when executor is None
- All 578 existing tests pass unchanged because they construct WorkerSession without an executor
- `_run_real()` calls the executor once, emits OUTPUT_CHUNK events via the on_chunk callback, and produces a MissionResult on completion or failure
- Pre-flight and post-execution cancel checks preserve cooperative interruption semantics

**Parent launch path** (`ui/app.py`):
- New `_launch_worker_session()` method on `DualLLMWorkbench`
- Accessible via Run → Launch Worker Session… menu item
- Constructs WorkChunk, MissionProfile, and ProviderTurnAdapter from current config
- Creates and starts the WorkerSession, opens a bound WorkerWindow
- Parent retains no execution lifecycle ownership — the session owns the provider turn entirely

### What was NOT changed (churn guards honored)

- `services/loop_engine.py` — not renamed, not relocated, not modified
- `services/engine_bridge.py` — not modified
- `services/conversation_service.py` — not modified
- No module renames or relocations
- No broad engine restructuring
- No full interruption architecture — only pre/post cancel checks in `_run_real()`
- No speculative abstractions

### Intentional deferrals

1. **Multi-turn worker sessions** — `_run_real()` executes a single provider turn. Multi-turn looping (with interrupt/resume cycles between turns) is a natural v4.6.17+ extension.
2. **Full CooperativeInterrupt exception seam** — cancel is checked at boundaries but there is no mid-stream interrupt plumbing through the provider SDK yet.
3. **Worker session result feedback to parent transcript** — the WorkerWindow displays the session transcript, but the result is not committed back to the parent ConversationService transcript.
4. **Stop event propagation to ProviderTurnAdapter** — the adapter creates a local stop_event; wiring the session's cancel flag through to the provider's stop_event is deferred.

### Files changed

New files:
- `core/session_executor.py` — SessionTurnExecutor protocol + SessionTurnResult
- `services/session_turn_adapter.py` — ProviderTurnAdapter concrete executor
- `tests/test_session_executor.py` — 15 focused tests

Modified files:
- `core/session.py` — executor parameter, _run() dispatch, _run_real(), _run_stub() extraction
- `ui/app.py` — imports, _worker_window field, Run menu, _launch_worker_session()
- `core/types.py` — version bump
- `pyproject.toml` — version bump
- `__init__.py` — version bump

### Gate results

- pytest: 593 passed, 2 skipped
- ruff: 0 errors
- mypy: 0 errors, 52 source files

## D126 — De-Legacy Consolidation Sprint

**Date:** 2026-03-31  
**Builder:** Claude Opus 4.6 (v4.6.17)  
**Status:** Accepted  
**Auditor:** Gemini (dispatch prompt locked before build)

**Decision:** Execute a bounded de-legacy consolidation sprint. Promote WorkerSession to the canonical execution path for normal interactive runs (manual sends, bridge step). Demote legacy parent-owned execution to compatibility/fallback for bridge_auto only.

### R1A — Settings objective shadow removal

Removed `_objective_var` shadow `tk.StringVar()` from `SettingsDialog`. Both the Objective & Runtime tab and the Prompts tab now bind directly to the parent's canonical `objective_var`. Profile save/load reads/writes the canonical var. Objective edits no longer require Apply/Done to take effect — they are live-bound.

### R1B — Debounced config save

Added `_save_config_debounced()` with an 800ms after() debounce window. Multiple rapid settings changes collapse into a single write. `_flush_pending_save()` is called on dialog close and app shutdown to ensure no edits are lost silently. SettingsDialog `_apply()` now uses the debounced path.

### R2C — Centralized run-state controller

Added `AppRunState` enum (IDLE, WORKER_RUNNING, BRIDGE_RUNNING, LEGACY_RUNNING, CANCELLING) and `_set_run_state()` method. All execution entry/exit paths go through this method, which atomically updates the stop button and all send/bridge buttons. Eliminates scattered `_sync_stop_button()` + per-button `.config(state=...)` calls that could strand controls in disabled state. `_require_idle()` now checks `_is_idle()` instead of inspecting `_svc.busy` and `_loop_engine.is_running` separately.

### R2D — Worker registry

Replaced singular `_worker_window` with `_worker_registry: dict[str, _WorkerEntry]`. Registry entries track session, window, and completion status. `_on_worker_complete()` callback cleans up entries on terminal state. Multiple concurrent windowed worker sessions are now supported.

### R3 — Execution migration

Manual sends (`send_to_openai`, `send_to_anthropic`, `send_to_gemini`) and `bridge_step` now route through `_start_session_send()` → WorkerSession-owned execution. The parent polls the headless session via `_poll_active_session()` using Tkinter `after()`, renders streaming chunks into the main transcript, and commits the final response to ConversationService on completion. Bridge auto remains as the only legacy LoopEngine-owned path (DEFER-LEGACY-01).

### R4 — Explicit callback injection

`WorkerWindow` now accepts an `on_complete: Callable[[str, MissionResult | None], None] | None` parameter. The completion callback fires exactly once when the session reaches a terminal state (via polling in `_poll_events`). No `master` introspection required.

### R5 — Honest worker affordances

- Interrupt button relabeled to "Request Pause" (boundary-only cooperative pause)
- Detach option removed from close-confirm dialog — reattach is not implemented, so detach would create orphan sessions with no UI control
- Close-confirm dialog simplified to two actions: Cancel & Discard, Return

### R6 — Output dedupe

`_run_real()` now tracks whether streaming chunks were emitted via a `streamed` flag. The final full-text OUTPUT_CHUNK is only emitted when streaming was NOT used. This prevents duplicate content when the same text is emitted both as stream chunks and as a final block.

### Legacy demotion status

| Flow | Owner | Status |
|------|-------|--------|
| Manual send (→ OpenAI/Claude/Gemini) | WorkerSession | **Migrated** (D126) |
| Bridge step | WorkerSession | **Migrated** (D126) |
| Bridge auto | LoopEngine (legacy) | **Bounded compatibility** (DEFER-LEGACY-01) |
| Worker launch (Run menu) | WorkerSession | Already canonical (D125) |
| `_start_turn` / `_handle_message` | ConversationService (legacy) | **Retained but no longer default** |

### Files changed

Modified files:
- `core/session.py` — R6 output dedupe (streamed flag)
- `ui/app.py` — R1B, R2C, R2D, R3 (major: ~200 lines added/changed)
- `ui/settings_dialog.py` — R1A (shadow removal), R1B (debounced save)
- `ui/worker_window.py` — R4 (callback injection), R5 (Detach removal, relabel)
- `core/types.py`, `pyproject.toml`, `__init__.py` — version bump

New files:
- `tests/test_delegacy.py` — 9 focused tests (2 run, 7 tkinter-gated)

### Gate results

- pytest: 595 passed, 9 skipped
- ruff: 0 errors
- mypy: 0 errors, 52 source files

## D127 — v4.7.0 Execution Completion Sprint

**Date:** 2026-03-31  
**Builder:** Claude Opus 4.6 (v4.7.0)  
**Status:** Accepted  
**Auditor:** Gemini (dispatch prompt locked with four mandatory contracts)

**Decision:** Evolve WorkerSession from single-turn executor into a mature multi-turn discourse engine with deep cancellation propagation and formal transcript integration.

### Part 1 — Multi-Turn Worker Sessions (DEFER-P3-01 resolved)

Converted `_run_real()` from single-pass to `while True:` cooperative loop:

- **Single-turn termination:** `MissionProfile.multi_turn=False` → exits after one provider call
- **Multi-turn loop:** After each provider turn, auto-pauses into PAUSED_FOR_OPERATOR. Waits for operator instruction via `_instruction_box` queue (blocking poll with cancel check)
- **Termination contract:** `[[DONE]]` instruction completes the session cleanly. Cancel at any point terminates into DISCARDED
- **Transcript accumulation:** `_transcript` list grows across turns; each executor call receives the full accumulated context without re-emitting the system prompt
- **MissionProfile.multi_turn** field added (default False — backward compatible)

### Part 2 — Deep Stop Propagation (DEFER-P3-04 resolved)

Plumbed `_cancel` event from WorkerSession through the executor stack:

- **Protocol change:** `SessionTurnExecutor.__call__` now accepts `stop_event: threading.Event | None`
- **Adapter wiring:** `ProviderTurnAdapter._execute_stream()` passes the event directly to `BaseProvider.generate_stream(stop_event=...)`
- **Cancellation fallback:** If stop_event fires mid-stream and the provider raises, the adapter catches the exception and returns `SessionTurnResult(cancelled=True)` instead of propagating an unhandled crash
- **Session handling:** `_run_real()` checks `result.cancelled` after each turn and routes to `_handle_cancel()` cleanly
- **SessionTurnResult.cancelled** field added (default False)

### Part 3 — Transcript Ownership & Commit (DEFER-P3-03 resolved)

Formalized transcript merge from worker sessions to parent database:

- **`_on_worker_complete()`** in `ui/app.py` now iterates `result.transcript` on COMPLETED
- **Merge rule:** Only canonical content lines are committed (meta-lines filtered: operator instructions, errors, stubs, completion reports)
- **Commit path:** Each canonical line is committed as a system turn via `ConversationService.add_system_turn()` with `[worker:{session_id}]` prefix
- **Dedupe guarantee:** The parent does NOT re-append text that was already rendered in the WorkerWindow during live streaming

### Part 4 — Bridge Auto Migration (DEFER-LEGACY-01)

**Intentionally deferred.** The multi-turn foundation needs live validation before porting the full LoopEngine orchestration loop (retry, fallback, consensus, compression, branch evaluation). Bridge auto remains as bounded legacy.

### Files changed

Modified files:
- `core/session.py` — multi-turn `_run_real()` loop, stop_event propagation
- `core/session_executor.py` — stop_event parameter, cancelled field
- `core/profiles.py` — multi_turn field
- `services/session_turn_adapter.py` — stop_event wiring, cancellation fallback
- `ui/app.py` — transcript merge in `_on_worker_complete()`, multi_turn profile for windowed sessions
- `core/types.py`, `pyproject.toml`, `__init__.py` — version bump

New files:
- `tests/test_v470.py` — 13 focused tests

Updated test files:
- `tests/test_session_executor.py` — stop_event parameter on fake executors
- `tests/test_delegacy.py` — stop_event parameter on fake executors

### Gate results

- pytest: 608 passed, 9 skipped
- ruff: 0 errors
- mypy: 0 errors, 52 source files

## D128 — v4.7.1 Worker UX & State Stabilization Sprint

**Date:** 2026-03-31  
**Builder:** Claude Opus 4.6 (v4.7.1)  
**Status:** Accepted  
**Auditor:** Gemini (dispatch prompt locked with mandatory constraints)

**Decision:** Stabilization pass — normalize WorkerWindow transcript rendering, fix broken UI lifecycle hooks, separate overloaded button semantics, add state audit logging.

### Part 1 — Worker UI & Lifecycle Fixes

**Typo fix:** "Cancel && Discard" → "Cancel & Discard" across all UI surfaces.

**Cancel lifecycle fix:** Cancel & Discard now: cancels execution → fires on_cancel callback (parent unregisters WITHOUT merge) → closes window. Semantic constraint: MUST NOT merge transcript, MUST discard session payload.

**Control surface split:** Replaced overloaded buttons with four distinct controls:
- **Request Pause** — interrupts active provider turn at safe boundary
- **Send** — sends input box text to worker loop. State constraint: if RUNNING, auto-triggers pause before enqueue (MUST NOT inject mid-stream)
- **Send to Main Chat** — exports worker output to main conversation. Payload constraint: if text selected → export selection; else → export last completed assistant turn
- **Cancel & Discard** — abort + drop results + close window

**New callbacks:** `on_cancel: Callable[[str], None]` and `on_send_to_main: Callable[[str, str], None]` added to WorkerWindow constructor. Parent wires `_on_worker_cancel` (unregister without merge) and `_on_worker_send_to_main` (commit text as system turn).

### Part 2 — Worker Transcript Normalization

Replaced raw chunk-by-chunk rendering with buffered turn assembly:
- Streaming chunks accumulate in `_stream_buffer`; `[streaming…]` marker shown during preview
- `_commit_stream_buffer()` replaces streaming preview with a single formatted turn (role header + content)
- `_finalize_turn()` handles non-streamed output
- Meta events (session started, operator instruction, completed, error) rendered with distinct style tags
- Double-render prevention: streaming preview replaced, not duplicated, by final render
- `_last_assistant_turn` tracked for "Send to Main Chat" payload

### Part 3 — State Audit Ledger

Structured logging via `core.logging_config.get_logger("ui.worker_window")` added:
- WorkerWindow: opened (session_id, chunk_id), closed, cancelled, send, send-to-main, state changes
- AppRunState transitions logged with prev → new
- Transcript merge decisions logged: COMMITTED (with count), DISCARDED (with reason), SKIPPED
- All logs include session_id for traceability in app.log

### Files changed

Modified files:
- `ui/worker_window.py` — complete rewrite (Part 1+2+3)
- `ui/app.py` — callback wiring, cancel/send-to-main handlers, enhanced logging
- `core/types.py`, `pyproject.toml`, `__init__.py` — version bump

New files:
- `tests/test_v471.py` — 19 focused tests (1 headless, 18 tkinter-gated)

### Gate results

- pytest: 609 passed, 27 skipped
- ruff: 0 errors
- mypy: 0 errors, 52 source files

## D130 — Transcript Cleanliness & Signal Separation Patch

**Date:** 2026-03-31  
**Builder:** Claude Opus 4.6 (v4.7.2)  
**Status:** Accepted  
**Auditor:** Gemini (dispatch prompt locked with mandatory constraints)

**Decision:** Presentation-only stabilization — unified transcript formatting, noise filtering, schema migration for visibility, and streaming discipline. No execution logic changes.

### Part 1 — Unified Transcript Formatting

Created `services/formatting.py` with canonical formatting functions:
- `format_turn_header(turn)` → `"User:"`, `"Assistant (OpenAI):"`, `"Plugin (word_count):"`, etc.
- `format_transcript_turn(turn)` → header + content (no timestamps, no markdown headers, no metadata)
- `format_transcript(turns)` → full transcript with blank-line separation and visibility filtering
- `format_transcript_markdown(turns)` → export format

All consumers now use this: main transcript (`_render_transcript`), worker window, clipboard copy, export. `TranscriptExportService.to_markdown()` delegates to the shared formatter.

### Part 2 — System / Worker Noise Filtering

Added `Turn.visibility` field (`"user"` or `"internal"`). Default is `"user"` (visible).

- Worker-merged turns committed via `_on_worker_complete()` use `visibility="internal"` — hidden from default transcript view
- "Send to Main Chat" turns use default `visibility="user"` — always visible
- `_transcript_debug_mode` flag on `DualLLMWorkbench` (default False) — when True, internal turns are shown
- `format_transcript()` and `_render_transcript()` both respect visibility filtering
- `ConversationService.add_system_turn()` gained `visibility` keyword parameter

### Part 3 — Migration Safety

Schema migration v5 via `persistence/migrations.py`:
- `ALTER TABLE turns ADD COLUMN visibility TEXT NOT NULL DEFAULT 'user'`
- All existing rows backfilled with `'user'` (visible) via the DEFAULT clause
- `SqliteStore.append_turn()` persists visibility; `load_turns()` reads it
- No destructive schema changes — purely additive

### Part 4 — Worker → Main Chat UX

`_render_single_turn()` in `ui/app.py` adds a render-time `(From Worker)` prefix for turns whose text starts with `[from worker:` or `[worker:`. This prefix is NOT persisted — it is idempotent on re-render.

### Part 5 — Streaming Discipline

Carried from D128: streaming chunks buffer in `_stream_buffer`, commit via `_commit_stream_buffer()` which replaces the `[streaming…]` preview with a single formatted turn. Chunks never render directly — only committed turns render. No duplicate or partial outputs.

### Files changed

New files:
- `services/formatting.py` — unified formatter
- `tests/test_d130.py` — 23 focused tests

Modified files:
- `core/types.py` — Turn.visibility field, version bump
- `persistence/migrations.py` — v5 migration
- `persistence/sqlite_store.py` — visibility in append_turn/load_turns
- `services/conversation_service.py` — visibility parameter on add_system_turn
- `services/transcript_export.py` — delegates to shared formatter
- `ui/app.py` — _transcript_debug_mode, _render_transcript rewrite, format_turn_header, (From Worker) prefix, Turn import, worker merge visibility
- `tests/test_transcript_export.py` — updated for unified format
- `tests/test_storage.py` — schema version 5 assertion
- `pyproject.toml`, `__init__.py` — version bump

### Gate results

- pytest: 634 passed, 29 skipped
- ruff: 0 errors
- mypy: 0 errors, 53 source files

## D131 — Bridge Auto Migration (DEFER-LEGACY-01 resolved)

**Date:** 2026-03-31  
**Builder:** Claude Opus 4.6 (v4.7.3)  
**Status:** Accepted  
**Auditor:** Gemini (dispatch prompt locked with phased decommission + safety contracts)

**Decision:** Port autonomous Bridge Auto orchestration to WorkerSession and perform controlled phased decommission of LoopEngine. WorkerSession is now the sole execution spine for all flows.

### Part 1 — Autonomous Loop & Provider Rotation

Extended `MissionProfile` with `autonomous: bool`, `max_auto_turns: int = 25`, `provider_rotation: tuple[str, ...]`. Extended `WorkerSession` with `executor_factory: Callable[[str], SessionTurnExecutor]` — creates per-provider executors during rotation. `_run_real()` now supports three modes: single-turn, multi-turn interactive, and autonomous rotation.

Autonomous mode: deterministic rotation (e.g. OpenAI → Gemini → Anthropic → repeat). No dynamic routing, no heuristics, no LLM-based selection. Strictly auditable.

### Part 2 — Controlled Decommission of LoopEngine

**Phase 1 (Migrate & Disable):** `bridge_auto()` completely rewritten — constructs WorkChunk, MissionProfile (autonomous=True), executor factory capturing frozen config snapshot, and starts WorkerSession. No LoopEngine invocation.

**Phase 2 (Deprecate & Guard):** `LoopEngine.start()` now raises `RuntimeError("LoopEngine is deprecated (D131). Use WorkerSession.")`. Module docstring marked deprecated. No silent fallback to legacy possible.

**Phase 3 (Cleanup):** LoopEngine module retained but guarded. 25 LoopEngine-specific tests marked with `@pytest.mark.skip(reason="LoopEngine deprecated (D131)")`. File not deleted — rollback safety preserved.

### Part 3 — Loop Exit Safety (MAX_AUTO_TURNS)

Three hard exits enforced:
1. `[[DONE]]` detected in provider output → COMPLETED
2. Operator cancel → DISCARDED (deep stop propagation)
3. `MAX_AUTO_TURNS` safety cap reached → COMPLETED with `[safety]` transcript entry

Default cap: 25 turns. Not heuristic, not dynamic.

### Part 4 — State and Lifecycle Safety

`AppRunState.BRIDGE_RUNNING` governs autonomous loop (now via WorkerSession, not LoopEngine). Request Pause interrupts at safe turn boundary. Cancel propagates through deep stop. Pause → operator instruction → `[[DONE]]` exits cleanly.

### Part 5 — Transcript Discipline

All autonomous turns route through existing `_poll_active_session()` → D130 formatting path. No direct chunk rendering. Buffer → commit → render ONCE. `Turn.visibility` respected.

### DEFER-LEGACY-01: RESOLVED

LoopEngine no longer owns any active execution path. WorkerSession is the sole execution spine for:
- Manual sends (send_to_openai/anthropic/gemini)
- Bridge step
- Bridge auto (autonomous rotation)
- Worker launch (multi-turn discourse)

### Files changed

Modified files:
- `core/profiles.py` — autonomous, max_auto_turns, provider_rotation
- `core/session.py` — executor_factory, three-mode _run_real(), [[DONE]]-after-pause
- `ui/app.py` — bridge_auto rewritten, unused imports removed
- `services/loop_engine.py` — deprecated docstring + RuntimeError guard
- `tests/test_execution_plan.py` — 25 LoopEngine tests skip-marked

New files:
- `tests/test_d131.py` — 8 focused tests

### Gate results

- pytest: 617 passed, 54 skipped
- ruff: 0 errors
- mypy: 0 errors, 53 source files

## D132 — P0 Data Loss & Telemetry Stabilization

**Date:** 2026-03-31  
**Builder:** Claude Opus 4.6 (v4.7.4)  
**Status:** Accepted  
**Auditor:** Gemini (dispatch prompt locked with session binding + incremental persistence contracts)

**Decision:** Fix critical data loss in Bridge Auto autonomous loop. Turns were only committed on COMPLETED, resulting in summary-only persistence. Added incremental per-turn persistence via TURN_COMPLETED event, schema v6 for per-turn cost, and TTS stop stabilization.

### Part 1 — P0 Data Loss Fix

**Root cause:** _poll_active_session() only committed turns on COMPLETED event. The autonomous loop accumulated turns in WorkerSession._transcript (a string list in the worker thread) but the parent never saw the individual turns — only the final summary report.

**Fix:** New TURN_COMPLETED event emitted after each successful provider turn in _run_real(). Payload carries full response text, provider, model, tokens. _poll_active_session() handles TURN_COMPLETED by:
1. Calling _svc.finalize_stream_turn() which writes to the ACTIVE conversation session_id
2. Applying cost metrics
3. Flushing cost to DB via _persist_session_usage()
4. Rendering transcript

**Session binding invariant:** Bridge Auto writes to the loaded conversation session (via ConversationService._session_id), NOT to the WorkerSession's internal runtime session_id. Internal worker ids never become the persistence target.

**COMPLETED handler simplified:** No longer commits any turns — they were already committed incrementally. Only logs the terminal event and flushes final cost.

### Part 2 — Schema v6 (Per-Turn Cost)

Migration v6: `ALTER TABLE turns ADD COLUMN cost_usd REAL NOT NULL DEFAULT 0.0`. Backfills existing rows with 0.0. Session cost is flushed to DB after every TURN_COMPLETED event, not just on shutdown.

### Part 3 — TTS Cost Sync & Stop Handling

**Per-chunk cost recording:** OpenAITTSBackend now emits a `cost_incurred` TTSEvent with accumulated cost after each successful API chunk response, before local playback. Playback stop cannot erase already-incurred cost.

**Stop exit suppression:** When `_stop_event.is_set()` and returncode is in {1, 9, 15}, the warning is suppressed to DEBUG level. Unexpected failures still logged at WARNING.

### Files changed

Modified files:
- core/events.py — TURN_COMPLETED event type
- core/session.py — emit TURN_COMPLETED after each turn in _run_real()
- ui/app.py — TURN_COMPLETED handler in _poll_active_session(), COMPLETED simplified
- persistence/migrations.py — v6 migration
- services/tts_service.py — per-chunk cost emit, stop exit suppression
- tests/test_storage.py, tests/test_d130.py — schema version assertions updated

New files:
- tests/test_d132.py — 10 focused tests

### Gate results

- pytest: 626 passed, 55 skipped
- ruff: 0 errors
- mypy: 0 errors, 53 source files
