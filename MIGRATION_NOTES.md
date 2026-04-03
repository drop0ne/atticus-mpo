## v4.6.1 → v4.6.2

**Backward compatible. No storage schema change outside model-catalog cache enrichment.**

### OpenAI catalog filtering and cache upgrade

- OpenAI live catalog fetch now preserves the model metadata exposed by the Models API (`id`, `object`, `created`, `owned_by`) in `~/.atticus/model_cache.json`.
- Cache schema bumped to **v2** for the richer entry format, while schema **v1** caches remain readable for backward compatibility.
- OpenAI live and cached catalogs now filter out non-chat families before populating the UI dropdown, preventing chat-completions requests from being sent to TTS, audio, image, realtime, and other non-chat models.

### Gemini provider cleanup

- Gemini now resolves a blank/default model selection to `gemini-2.5-flash`.
- Gemini system instructions are passed only through `GenerateContentConfig(system_instruction=...)`.
- Gemini `contents` now carries structured conversation history plus the shared objective, instead of the Atticus bridge envelope string.
- This prevents orchestration metadata such as transcript wrapper labels and internal tags from leaking into Gemini-visible user content.

### Regression coverage

- Added tests for OpenAI cache metadata persistence, legacy cache compatibility, and non-chat model filtering.
- Added tests for Gemini structured contents, system-instruction wiring, and default-model fallback.

---

## v4.5.2 → v4.6.0

**Backward compatible. No storage schema change. Prompt templating is request-bound and non-destructive.**

### Dynamic prompt variables

- Added `core/templating.py` with a safe regex-based resolver for `{{date}}`, `{{time}}`, `{{os}}`, and `{{clipboard}}`.
- Dynamic substitution occurs immediately before execution against a cloned per-request `AppConfig`, so prompt/objective text in the UI does not visibly change.
- Added `services.engine_bridge.resolve_prompt_config_for_request(...)` to resolve the objective plus the provider-specific system prompt at the bridge layer.
- Added a main-thread clipboard snapshot cache in `ui/app.py` so `{{clipboard}}` can be resolved safely without calling Tk clipboard APIs from background worker threads.
- Unknown tags remain unchanged. Empty or non-text clipboard content resolves to `[Clipboard Empty]`.
- Added regression tests covering resolver behavior, clipboard fallbacks, and request-bound config cloning.

---

## v4.5.1 → v4.5.2

**Backward compatible. No storage schema change. Windows TTS playback path changed.**

### Windows MP3 TTS playback path

- Windows TTS now requests `mp3` from the OpenAI speech API instead of forcing `wav`.
- Replaced the Windows `SoundPlayer` playback assumption with a PowerShell `System.Windows.Media.MediaPlayer` path intended for the default Windows output device.
- Added platform-aware temp-file suffix and audio validation handling so Windows can validate non-empty MP3 payloads without treating them as WAV containers.
- Added regression coverage for Windows MP3 response-format selection, temp-file suffix handling, and the MediaPlayer-based command path.
- Linux/macOS playback behavior is intentionally unchanged in this patch.

---

## v4.5.0 → v4.5.1

**Backward compatible. No storage schema change. No intended runtime behavior change.**

### Release metadata normalization and gate snapshot

- Normalized canonical version markers to `v4.5.1` / `4.5.1` across the runtime/package identity files.
- Removed stale hardcoded release labels from evergreen entrypoint/UI module docstrings.
- De-versioned evergreen `ARCHITECTURE.md` and `SECURITY.md` headers to reduce future drift.
- Refreshed `TEST_MATRIX.md` and `HANDOFF_STATE.yaml` to the current verified floor.
- Added an automated regression test to catch version drift between `core/types.py`, `__init__.py`, and `pyproject.toml`.
- TTS behavior is unchanged by this patch. Windows audible playback remains a required operator-side smoke test.

---

## v4.0.0a15 → v4.0.0a16

**Backward compatible. No storage schema change. Two new modules.**

### ExecutionPlan and LoopEngine foundation

New files:
- `core/execution_plan.py` — `RoutingMode`, `StopReason`, `MaxTurnsRule`, `ManualHaltRule`, `ExecutionPlan`, `RunState`, `make_plan()`
- `services/loop_engine.py` — `LoopEngine`, `TurnExecutor`, `EngineCallbacks`
- `tests/test_execution_plan.py` — 25 tests

Architecture: The `ExecutionPlan` is frozen at run start. The `LoopEngine` runs in a background daemon thread, executing turns via a `TurnExecutor` callback protocol. The UI subscribes to lifecycle callbacks and uses `after()` to marshal updates to the main thread. Thread-safe cancellation via `threading.Event`.

Not yet wired into the existing UI or conversation service — this is the foundation layer. The existing `bridge_auto` path continues to work unchanged.

---

## v4.0.0a14 → v4.0.0a15

- Added ATTICUS v6.4.1-aligned command handlers for `/quantize`, `/rehydrate`, `/avm`, `/sa_test`, and `/context_occam`.
- Extended `CommandContext` to carry a read-only transcript snapshot and current session id.
- Updated command dispatch in `ui/app.py` to pass transcript/session context into command handlers.
- Command results now render into the transcript as system turns prefixed with `[CMD]`.
- Added muted transcript styling for system-turn command output.
- Added 15 command-dispatch tests, bringing the suite to 316 passing tests.

# MIGRATION_NOTES.md — Atticus

## v4.0.0a13 → v4.0.0a14

**Backward compatible. No storage schema change.**

### 64-bit architecture diagnostics

- `EnvReport` expanded with `architecture: tuple[str, str]`, `maxsize: int`, `site_packages: tuple[str, ...]`, `is_64bit: bool` property
- Help → Environment dialog now shows runtime architecture section
- 32-bit Python displays red warning text

### Command dispatch system

- New `services/command_dispatch.py` with registry-based `/command` routing
- `_consume_input()` in `ui/app.py` now returns `bool` — `True` if a `/command` was intercepted
- All send and bridge methods check return value and skip provider dispatch for commands
- `ConversationService.add_system_turn()` added for command result turns
- 5 built-in commands: `/help`, `/env`, `/fresh`, `/cells`, `/knobs`
- Commands appear in transcript as user turn + system-turn result

---

## v4.0.0a9 → v4.0.0a10

**Backward compatible. No storage schema change. Default Anthropic model changed.**

### Anthropic catalog overhaul

1. **Default model changed**: `claude-sonnet-4-20250514` → `claude-sonnet-4-6`
   - Affects `AppConfig.anthropic_model`, `ViewConfigInput.anthropic_model`, `config_from_dict()` fallback
   - Existing saved configs that specify the old model will continue to work (the model ID is still in the catalog as legacy)

2. **Structured catalog** (`_ANTHROPIC_CATALOG`) replaces flat string list
   - Models now carry display_name, generation bucket, capability metadata
   - Preferred: claude-sonnet-4-6, claude-opus-4-6, claude-haiku-4-5-20251001
   - Previous: claude-sonnet-4-5, claude-opus-4-5, claude-opus-4-1
   - Legacy: claude-sonnet-4-20250514

3. **ModelOption expanded** with new fields:
   - `generation: ModelGeneration` (preferred / previous / legacy)
   - `context_window: int | None`
   - `max_output_tokens: int | None`
   - `thinking_support: bool`

4. **ModelStatus expanded** with `LEGACY` value

5. **UI display names** — Anthropic dropdown shows human-readable labels with status markers. Internal model_id preserved for API requests via display-to-id mapping.

6. **Capability display** — Source label shows context window, thinking support, and generation for selected model.

### Compatibility

- OpenAI and Gemini catalogs: unchanged
- Cache serialization: unchanged (cache stores model_id strings, not display names)
- Live/cache/fallback chain: unchanged
- Selection persistence: preserved via model_id matching

---

## v4.0.0a7 → v4.0.0a8

**Backward compatible. No storage schema change. No config file key change.**

### Bug fixes (from desktop testing)

1. **Logging format crash fixed**
   - `_write_cache()` in `model_catalog.py` used `%d` format specifier but received a string.
   - Changed to `%s` for safety. This crashed the logging handler on Windows Python 3.11.

2. **Anthropic top_p guard expanded to all models**
   - The API now rejects `temperature` + `top_p` together on ALL Claude models, not just opus.
   - `_needs_top_p_guard()` now unconditionally returns True.
   - Applied in both `generate()` and `generate_stream()`.

3. **Fallback model catalogs updated**
   - OpenAI: added gpt-5.2, gpt-5.2-mini, gpt-5.2-nano, gpt-4.1-mini, gpt-4.1-nano. Removed o-series (o3, o3-mini, o4-mini) — they reject temperature/top_p and ATTICUS has no OpenAI parameter guard.
   - Anthropic: added claude-opus-4-6, claude-sonnet-4-6, claude-sonnet-4-5, claude-opus-4-5, claude-opus-4-1. Removed claude-3-5-haiku-20241022.
   - Gemini: unchanged.

### ATTICUS v6.4.1 memory cell hydration

Ingested 18 cells from the operator-provided 70-cell archive into the builtin memory system:

- **9 governance cells**: safeguard core, human authority, factuality, scope discipline, red flag/RVC, refusal boundaries, privacy/OPSEC, sanity mirror, freshness validation
- **5 runtime cognitive cells**: HCII v1.2, AVM core, red flag alert, RVC gate, bounded next step
- **4 overlay cells**: toolbelt, engagement SOP, public comment SOP, status report style

Created two new builtin packs:
- **ATTICUS 6.4.1 — Governance** (11 cells)
- **ATTICUS 6.4.1 — Full Stack** (22 cells)

Completeness: **Partial**. Registry, schema, bundle, memory authority protocol, investigation, and command cells remain as documented gaps.

---

## v4.0.0a6 → v4.0.0a7

**Backward compatible. One-time runtime path migration added.**

### What changed

1. **Canonical runtime directory migrated to `~/.atticus/`**
   - Added `persistence/path_migration.py` with `ensure_atticus_dir()`.
   - On startup, ATTICUS now prepares `~/.atticus/` and copies legacy files from
     `~/.dual_llm_workbench/` on first run when needed.
   - Migration is copy-only; the legacy directory is left in place as a backup.
   - A marker file `.migrated_from_workbench` prevents repeated migration.

2. **Config, DB, and log paths now use the ATTICUS directory**
   - `config.json`, `transcripts.db`, and `app.log` are now canonicalized under `~/.atticus/`.
   - The model catalog already used the ATTICUS path, so runtime storage is now unified.

3. **ATTICUS env-var aliases added for unsafe developer gates**
   - `ATTICUS_INSECURE_PLAINTEXT=1` now works alongside the legacy `WORKBENCH_INSECURE_PLAINTEXT=1`.
   - `ATTICUS_ENABLE_CODE_RUNNER=1` now works alongside the legacy `WORKBENCH_ENABLE_CODE_RUNNER=1`.
   - The ATTICUS alias takes precedence when both are present.

4. **SettingsDialog gained per-provider refresh buttons**
   - Each API key row now has `↻ Refresh`.
   - Refresh uses `ModelCatalogService.get_models(..., force_refresh=True)` in a background thread.
   - The parent model combobox values/source labels are updated via `after()` and preserve the previous selection.

### Compatibility notes

- Existing installs continue to work. The first ATTICUS run copies legacy runtime files into `~/.atticus/`.
- The legacy `~/.dual_llm_workbench/` directory is not deleted.
- Legacy `WORKBENCH_*` env vars remain accepted for compatibility.
- No new dependencies were added.

---

# MIGRATION_NOTES.md — Atticus

## v4.0.0a5 → v4.0.0a6

**Backward compatible. No storage schema change. No config file key change.**

### What changed

1. **Model catalog service (`providers/model_catalog.py`)**
   - New module with `ModelOption`, `ModelSource`, `ModelStatus`, `CatalogResult` typed dataclasses.
   - `ModelCatalogService` provides `get_models(provider, api_key, force_refresh)` with 3-tier
     fallback: live API fetch → cached last-known-good → hardcoded fallback.
   - Live fetch implementations for OpenAI, Anthropic, and Gemini.
   - Cache written to `~/.atticus/model_cache.json` (canonical ATTICUS path).
   - Hardcoded fallback catalogs dated 2026-03-26.

2. **Model selector Comboboxes replace free-text Entry widgets**
   - `ui/app.py` `_build_provider_panel()` now uses `ttk.Combobox` for model selection.
   - Comboboxes are populated from fallback catalog on startup.
   - Comboboxes remain editable — operators can type custom model IDs directly.
   - Source labels (`[fallback]`, `[cache]`, `[live]`) shown per provider.

3. **Model catalog refresh via menu bar**
   - `View → Refresh Model Catalog` triggers background threaded fetch for all providers.
   - Previous model selections are preserved across refresh.
   - Results applied back to comboboxes via `self.after()` (Tkinter-safe thread callback).

4. **Anthropic opus parameter guard**
   - `_needs_top_p_guard(model)` in `anthropic_provider.py` strips `top_p` for opus-class
     models that reject `temperature` + `top_p` together.
   - Applied in both `generate()` and `generate_stream()`.

### New files

- `providers/model_catalog.py` — model discovery service
- `tests/test_model_catalog.py` — 19 tests for catalog service

### Compatibility notes

- No config format changes. Existing model strings in saved configs work unchanged.
- Combobox is editable — custom model IDs typed by the operator are preserved.
- The `~/.atticus/` directory is created on first cache write. Legacy `~/.dual_llm_workbench/`
  continues to be used for config and DB (migration planned for a future sprint).

---

## v4.0.0a4 → v4.0.0a5

**Backward compatible. No storage schema change. No config file key change.**

### What changed

1. **Hidden prompt widget bridge removed**
   - Deleted the invisible `ScrolledText` prompt widgets from `ui/app.py`.
   - Base provider prompts now live as plain string attributes on the app controller.
   - `_read_view_input()` and `_apply_config()` now read/write those strings directly.

2. **SettingsDialog prompt sync simplified**
   - `ui/settings_dialog.py` now loads prompt text from app string attributes.
   - Apply & Save writes prompt strings back into app state, then saves config.

3. **Import Profile added**
   - New File menu command: `Import Profile…`
   - Reads exported JSON profiles and applies non-secret configuration.
   - Preserves current API keys when imported key fields are blank.

4. **Test coverage expanded**
   - Added three profile-import tests covering key preservation, non-secret overwrite, and empty-object defaults.

### Compatibility notes

- Exported no-secrets profiles remain compatible.
- Import Profile is designed to complement no-secrets export without erasing working credentials.
- SQLite schema is unchanged.

---

## v4.0.0a3 → v4.0.0a4

**Backward compatible. No storage schema change. No config file key change. UI layout change.**

### What changed

1. **SettingsDialog introduced (`ui/settings_dialog.py`)**
   - API keys and base provider prompts moved from the main window into a modal dialog.
   - Accessible via Edit → Settings & Prompts menu, or the "Edit Settings & Prompts" button in the
     prompt layers panel.
   - Fresh widgets created inside dialog. Values synced on open / written back on Apply & Save.
   - No widget reparenting (Tkinter-safe).

2. **Menu bar added to main window**
   - File: Save Config, Export Profile (No Secrets), Export Transcript (MD/JSONL), Quit
   - Edit: Settings & Prompts
   - View: Preview Compiled Prompts

3. **Provider panel de-squashed**
   - API key entry fields removed from the main window provider panel.
   - Model selectors and temperature/top_p sliders remain visible.

4. **Prompts panel replaced**
   - Three full-size ScrolledText editors replaced with a compact summary panel.
   - Hidden ScrolledText widgets instantiated (not gridded) as a compatibility bridge for
     `_read_view_input()` and `_gather_config()`.
   - **TODO(a5):** Remove hidden widgets; move prompt state into typed config/viewmodel.

5. **Button row simplified**
   - Save config, Preview prompts, and Export buttons removed from the input button row.
   - Now accessible via menu bar. Only orchestration and plugin buttons remain in the button row.

6. **Export Profile (No Secrets)**
   - New File menu command. Serializes config as JSON with API key fields set to empty strings.

### New file

`ui/settings_dialog.py` — modal settings dialog for API keys and base prompts.

### Compatibility notes

- `_read_view_input()` and `_gather_config()` are unchanged. They still read from the hidden
  ScrolledText widgets, which are synced by the SettingsDialog on Apply & Save.
- Config file format is unchanged. No new keys.
- SQLite schema is unchanged. No migration needed.

---

## v4.0.0a2 → v4.0.0a3

**Backward compatible. No storage schema change. Config persistence extended.**

### What changed

1. **TurnPolicy SINGLE now has real UI behavior**
   - When the policy is `single`, the bridge buttons are disabled in the UI.
   - If a bridge action is invoked anyway, the UI shows an informational dialog and returns without dispatching.

2. **Orchestrator max turns now follows the UI spinbox**
   - `ViewConfigInput.auto_turns` is now captured by `WorkbenchViewModel` and used by `orchestrator_config().max_turns` instead of the old hardcoded value of `6`.

3. **turn_policy persists across save/load**
   - Added `turn_policy: str = "bridge"` to `AppConfig` for persistence only.
   - `config_to_storable_dict()` now writes `turn_policy`.
   - `config_from_dict()` restores it.
   - `ui/app.py` `_apply_config()` syncs the loaded value back into `OrchestratorState`.

4. **build_config() now self-synchronizes turn policy**
   - `WorkbenchViewModel.build_config()` applies `raw.turn_policy` to the orchestrator directly.
   - This removes dependence on UI-specific belt-and-suspenders sync.

### Test changes

Added 4 tests:
- `test_orchestrator_config_single_policy_preserves_value`
- `test_orchestrator_config_max_turns_from_build_config`
- `test_build_config_syncs_turn_policy`
- `test_config_roundtrip_includes_turn_policy`

### Version bump

`4.0.0a2` → `4.0.0a3`

---

# MIGRATION_NOTES.md — Atticus

## v4.0.0a1 → v4.0.0a2

**Backward compatible. Automatic schema migration. No config file key change.**

### SQLite schema migration v1 → v2

`ALTER TABLE sessions ADD COLUMN active_pack_id TEXT`

This migration runs automatically on database open. Existing sessions get `active_pack_id = NULL`.
No manual migration needed.

### SessionInfo new field

`active_pack_id: str | None = None`

Added as an optional field with default `None`. Existing code constructing `SessionInfo` without
this field continues to work.

### SqliteStore API additions

- `new_session()` accepts optional `active_pack_id` parameter
- `update_session_pack_id(session_id, pack_id)` — new method

### WorkbenchViewModel API additions

- `set_turn_policy(policy: TurnPolicy)` — canonical write path for UI turn policy changes
- `on_session_created()` and `on_session_loaded()` now restore `active_pack_id` from session
- `orchestrator_config()` reads `turn_policy` from `orchestrator.turn_policy` (was hardcoded BRIDGE)

### UI additions (ui/app.py)

- TurnPolicy Combobox in objective panel (single/bridge/critique)
- Pack selection persists to DB on change
- Session load restores pack combobox state
- `_start_turn()` passes `orch=` to `request_turn()`

### pyproject.toml version bump

`4.0.0a0` → `4.0.0a2`

---

## v4.0.0a0 → v4.0.0a1

**Backward compatible. No storage schema change. No config file key change.**

### New AppConfig field

`active_pack_id: str | None = "engineering_standard"`

Added to `AppConfig`. Existing config.json files without this key default to
`"engineering_standard"`. No manual migration needed.

### Memory cell API additions (all additive)

New module-level helpers in `core/memory_cells.py`:
  - `list_cell_packs()` → list of `CellPack`
  - `get_cell_pack(pack_id)` → `CellPack | None`
  - `get_registry()` → module-level `MemoryCellRegistry`
  - `validate_memory_cell(cell)` → `list[CellValidationError]`

New types: `CellPack`, `CellValidationError`, `MemoryCellRegistry`

Existing `list_memory_cells()`, `get_memory_cell()`, `compile_system_prompt()` unchanged.

### conversation_service.request_turn() signature change

Added optional `orch: OrchestratorConfig | None = None` parameter.
Existing callers that omit `orch` get identical behavior to v4.0.0a0.

### UI: pack selector added to Objective panel

A "Memory pack" combobox now appears in the Objective & runtime panel.
The default selection is "Engineering Standard". Changing the pack updates
`active_memory_cells` in the config automatically.

### mypy errors resolved (13 pre-existing errors from v4.0.0a0)

All were in `persistence/config_store.py`, `providers/openai_provider.py`,
`providers/anthropic_provider.py`, and `providers/gemini_provider.py`.
No behavioral change — type annotation corrections only.

---

Dual LLM Workbench

## v3.2.0 → v3.2.1

**Packaging fix only. No source logic changed. No user migration required.**

### What broke

`pip install -e '.[dev]'` failed in setuptools 68+ with two independent errors:

1. `BackendUnavailable: Cannot import 'setuptools.backends.legacy'`
   The `build-backend` key had a non-existent module path.
   Fixed: `setuptools.backends.legacy:build` → `setuptools.build_meta`

2. `Multiple top-level packages discovered in a flat-layout`
   setuptools 68+ requires explicit package discovery config for flat-layout projects.
   Fixed: added `[tool.setuptools.packages.find]` section with explicit `include` list.

3. Version mismatch: `pyproject.toml` said `3.1.0`, `HANDOFF_STATE.yaml` said `3.2.0`.
   Fixed: `pyproject.toml` now reads `3.2.0`.

### Impact

No behavioural changes. If you were running the app directly with `python main.py`
(not via editable install), nothing changed. If you were using `pip install -e .`,
you now need to re-run the install against the fixed `pyproject.toml`.

### Re-install

```bash
pip install -e '.[dev]'
# verify:
pip show dual-llm-workbench  # should show Version: 3.2.0
```

---

## v3.1 → v3.2

### Breaking: secret storage behavior

v3.1 silently fell back to plaintext JSON when keyring was unavailable.
v3.2 refuses that path without explicit opt-in.

**If you run the app and keys are not loading:**
1. Check that `keyring` is installed: `pip install keyring`
2. Re-save config from the UI — keys will be written to the OS keyring
3. Or: set `WORKBENCH_OPENAI_KEY` and `WORKBENCH_ANTHROPIC_KEY` env vars
4. Or (developer only): set `WORKBENCH_INSECURE_PLAINTEXT=1`

Existing plaintext config files are **not deleted**. Non-key settings (models,
prompts, temperature) continue to load from config.json in all modes.

### Breaking: PythonSandboxPlugin renamed to CodeRunnerPlugin

| v3.1 | v3.2 |
|---|---|
| `PythonSandboxPlugin` | `CodeRunnerPlugin` |
| `sandbox_enabled=True` (UI only) | UI gate + `WORKBENCH_ENABLE_CODE_RUNNER=1` env var |
| `requires_sandbox` field on PluginInfo | `requires_code_runner` field on PluginInfo |
| `AppConfig.sandbox_enabled` | `AppConfig.code_runner_enabled` |

`sandbox_enabled` is still accepted as a keyword argument on `plugin.run()` for one
release (migration compat). It will be removed in v4.

### Non-breaking: StrEnum

Speaker, Role, and ProviderName now inherit from `StrEnum` instead of `(str, Enum)`.
Behavior is identical: enum members are strings, `.value` works, iteration works.
No code changes needed for callers.

### Config file key names (unchanged from v3.0/v3.1)

Config JSON key names are unchanged. `sandbox_enabled` in a v3.1 config.json is
read as `code_runner_enabled` transparently via `config_from_dict`.

### Database schema (unchanged)

No migration required. Schema v1 is still current.

---

## v3.0 → v3.1

- ViewModel extracted: `services/viewmodel.py`
- Integration tests added: `tests/test_integration.py`, `tests/fakes.py`
- Makefile added

## v2.1 → v3.0

Full architecture refactor. See original MIGRATION_NOTES in v3.0 package.
Key changes: flat modules → package layout, AppConfig key fields renamed
(`openai_api_key` → `openai_key`), generate() returns tuple[str, int].

---

## v3.2.1 → v4.0.0a0

**Partial Atticus transition. Not the full framework migration yet.**

### What changed

1. Product identity moved to **Atticus** in the UI and package metadata.
2. Added a typed **memory-cell** foundation for provider prompt initialization.
3. Added **Gemini** provider support through the registry/adapter model.
4. Bridge routing now works across the configured provider set, not just OpenAI ↔ Anthropic.
5. Added compiled prompt preview and clearer provider-control labels in the UI.

### What did not change yet

- storage path remains `~/.dual_llm_workbench/` for backward compatibility
- unsafe code runner posture remains unchanged
- full Atticus cell-pack management UI does not exist yet
- advanced orchestration modes do not exist yet

### Manual verification still needed

1. launch the renamed Atticus UI on a desktop machine
2. verify OpenAI, Anthropic, and Gemini live calls with real API keys
3. verify compiled prompt preview content and memory-cell layering
4. verify ATTICUS_* and legacy WORKBENCH_* environment variable aliases


## v4.0.0a5

- Removed the hidden ScrolledText prompt bridge from `ui/app.py` and moved base provider prompt state to plain string attributes on the app controller.
- Updated `SettingsDialog` to read/write prompt strings directly.
- Added `File → Import Profile…` to load JSON profiles while preserving existing API keys when imported key fields are blank.
- Added three profile-import tests covering key preservation, non-secret overwrite, and default handling for empty objects.


## v4.0.0a8 → v4.0.0a9

- Added `enabled_providers` to persisted runtime config and UI read/apply paths.
- Added provider enable/disable checkboxes to the main provider panel.
- Bridge participant selection now respects enabled providers in addition to configured keys.
- Added starter-provider validation for bridge step/auto runs.
- Added `core/env_diagnostics.py` and `Help → Environment…` for interpreter/package inspection.


## v4.0.0a12 → v4.0.0a13

- Added structured **OpenAI** fallback catalog with preferred (`gpt-5.2`, `gpt-5-mini`, `gpt-5-nano`), previous (`gpt-5`, `gpt-4.1`, `gpt-4.1-mini`, `gpt-4.1-nano`), and legacy (`gpt-4o`, `gpt-4o-mini`) buckets.
- Added structured **Gemini** fallback catalog with preferred (`gemini-2.5-pro`, `gemini-2.5-flash`, `gemini-2.5-flash-lite`), preview (`gemini-3-pro-preview`), and previous (`gemini-2.0-flash`) entries.
- Live and cached model IDs are now enriched with structured metadata when they match known catalog entries.
- README was rewritten to describe ATTICUS as a governed multi-provider orchestrator instead of a narrow migration snapshot.
- ARCHITECTURE.md and SECURITY.md were synchronized with current ATTICUS runtime paths, provider model catalogs, memory-cell packs, and secret-handling policy.


## v4.0.0a16 → v4.0.0a18

- `bridge_auto()` now uses `LoopEngine` instead of the legacy UI-driven auto-step loop.
- Added `services/engine_bridge.py` to bridge synchronous engine turns to `ConversationService.request_turn()`.
- Added `TurnMetrics` and `TurnExecutionResult` so engine-driven turns can publish telemetry and halt semantics.
- Added `FallbackRoutingPolicy` to `ExecutionPlan` for one-shot fallback-only routing.
- Added soft-cancel handling for engine-driven runs: stop requests halt loop progression and suppress late private-queue results without claiming hard provider transport abort.
- Added UI engine-state and last-turn metrics labels to improve operator visibility during auto runs.


## a18 → a19
- Added engine streaming callbacks with UI-safe partial render preview.
- Added explicit fallback-provider selection and retry-once runtime config.
- Added bounded retry policy and precedence tests.


## a20 → a21 — Compression scaffolding and cost telemetry service

### Summary
- Added `CompressionPolicy` to `ExecutionPlan` and `make_plan()`.
- Added `services/cost_service.py` to aggregate session cost from `TurnMetrics`.
- Added compression interval detection/logging to `LoopEngine` without executing a provider turn.
- Normalized `providers/openai_provider.py` import guard to remain strict-mypy clean while preserving the public `OpenAI` symbol used by tests.

### Important implementation boundary
- a21 **does not** execute a real compression turn. The engine only detects that compression would be due and logs the event. Transcript mutation and background summary execution are deferred until executor side effects are isolated.

### Telemetry note
- `TurnMetrics` in a21 exposes `token_count` and `estimated_cost_usd`. It does **not** yet expose distinct input/output token counts. `CostService` therefore uses `estimated_cost_usd` when present, and otherwise estimates with `token_count` as output usage only.
