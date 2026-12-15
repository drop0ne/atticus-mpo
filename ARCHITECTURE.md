# ARCHITECTURE.md — ATTICUS MPO

## Overview

ATTICUS is a governed multi-provider AI orchestrator with two desktop entry paths during the PySide6 migration. The architecture is intentionally layered and flat to keep imports predictable, testing practical, and provider logic separate from UI code.

Application build **v5.1.0b3** · SQLite schema **9** · Embedded framework **ATTICUS v6.4.1-HCII**. The MPO development packet specification remains 1.3.

---

## Package Structure

```
atticus/
├── main.py
├── core/
│   ├── types.py                # APP_VERSION, FRAMEWORK_VERSION, enums, protocols, typed dicts
│   ├── errors.py               # Exception hierarchy
│   ├── logging_config.py       # Structured logging setup
│   ├── env_diagnostics.py      # Runtime environment inspector
│   ├── memory_cells.py         # Typed cell definitions, registry, packs, prompt compilation
│   ├── trace_context.py        # Thread-local correlation context [PROTECTED]
│   ├── session.py              # WorkerSession: headless execution model [PROTECTED]
│   └── component_identity.py   # ComponentInfo registry, IntrospectionService
├── persistence/
│   ├── config_store.py         # Config read/write with SecretStr
│   ├── migrations.py           # Schema migration chain [PROTECTED]
│   ├── path_migration.py       # Legacy path copy-migration
│   └── sqlite_store.py         # Session/transcript persistence [PROTECTED]
├── providers/
│   ├── base.py                 # Abstract provider interface
│   ├── model_catalog.py        # Structured catalog service
│   ├── openai_provider.py      # OpenAI adapter
│   ├── anthropic_provider.py   # Anthropic adapter
│   ├── gemini_provider.py      # Gemini adapter
│   ├── ollama_provider.py      # Ollama adapter
│   └── registry.py             # Provider factory and capability resolution
├── plugins/
│   ├── base.py                 # Plugin abstractions
│   ├── registry.py             # Plugin registry
│   └── builtins/               # Built-in plugins (CodeRunner, etc.)
├── services/
│   ├── orchestrator.py         # OrchestratorState, run-phase tracking
│   ├── transcript_manager.py   # Authoritative in-memory transcript source of truth
│   ├── session_turn_adapter.py # ProviderTurnAdapter, typed turn conversion
│   ├── viewmodel.py            # UI state boundary (WorkbenchViewModel)
│   ├── session_workspace.py    # Session context and composer drafts
│   ├── settings_controller.py  # Process settings, validation and durable saves
│   ├── cost_service.py         # Token cost attribution
│   ├── tts_service.py          # Text-to-speech pipeline
│   └── audit_service.py        # Durable audit trail [PROTECTED]
├── ui/
│   ├── qt_workbench.py         # Desktop startup and window composition
│   ├── qt_actions.py           # Shared menu and control actions
│   ├── qt_conversation.py      # Conversation presentation
│   ├── qt_turns.py             # Qt event-loop binding to headless manual turns
│   ├── qt_provider_settings.py # Provider and execution settings editor
│   ├── app.py                  # Full Tk operator console, bridge and worker controls
│   ├── settings_dialog.py      # Settings panel
│   └── boot_screen.py          # Launch screen
└── tests/
    ├── test_session_seed_speaker_fidelity.py
    ├── test_bridge_auto_seed_continuity.py
    ├── test_mission_result_fallback.py
    ├── test_stream_epoch.py
    ├── test_committed_boundary_mark.py
    ├── test_session_status_restoration.py
    ├── test_recovery_sentinel.py
    └── ...
```

Items marked `[PROTECTED]` must not be modified without explicit sprint scope authorization (see `DEV_LIFECYCLE.md`).

---

## Layer Responsibilities

| Layer | Responsibility | Boundary Rule |
|-------|---------------|---------------|
| `core/` | Types, errors, logging, environment diagnostics, memory cells, trace context | No provider or UI networking logic |
| `persistence/` | Config, path migration, SQLite session storage | Canonical runtime path is `~/.atticus/` |
| `providers/` | Provider adapters, registry, model catalogs, capability resolution | Live/cache/fallback model selection happens here |
| `plugins/` | Plugin abstractions and builtins | Unsafe tools stay default-off |
| `services/` | Orchestration, transcript state, viewmodel assembly, routing, cost, TTS | No Tk widgets |
| `ui/` | PySide6 session workbench and full Tkinter operator console | Renders state and dispatches actions only |

---

## Tk console runtime flow

```
┌──────────────────────────────────────────────────────────────┐
│                        OPERATOR SURFACE                      │
│                      Tkinter Desktop UI                      │
│                    ui/app.py, settings_dialog.py             │
└──────────────────────────┬───────────────────────────────────┘
                           │ button handlers, render loop
                           ▼
┌──────────────────────────────────────────────────────────────┐
│                    VIEW / CONTROL LAYER                      │
│         ViewModel, control flow, session/run-state glue      │
│                     services/viewmodel.py                    │
└──────────────────────────┬───────────────────────────────────┘
                           │ state queries, action dispatch
                           ▼
┌──────────────────────────────────────────────────────────────┐
│                 ORCHESTRATION / SERVICE LAYER                │
│       TranscriptManager, Orchestrator, Cost, TTS, Audit      │
│                    services/*.py                             │
└──────────────────────────┬───────────────────────────────────┘
                           │ turn execution, provider calls
                           ▼
┌──────────────────────────────────────────────────────────────┐
│                     PROVIDER LAYER                           │
│     OpenAI, Anthropic, Gemini, Ollama adapters + registry    │
│                    providers/*.py                            │
└──────────────────────────┬───────────────────────────────────┘
                           │ persistence, config
                           ▼
┌──────────────────────────────────────────────────────────────┐
│                    PERSISTENCE LAYER                         │
│          SQLite store, config store, migrations              │
│                    persistence/*.py                          │
└──────────────────────────────────────────────────────────────┘
```

---

## Canonical Send Path

After the Recovery Program (Phases 1–6), there is **one authoritative send path** for all user-initiated turns:

1. **UI action** (Send button, Bridge Step, Bridge Auto) → calls into `ui/app.py` handlers
2. **Seed construction** → `TranscriptManager.get_committed_typed_turns()` provides the canonical conversation history
3. **WorkerSession construction** → `WorkerSession` receives `seed_turns` as read-only context
4. **Provider dispatch** → `ProviderTurnAdapter.adapt_typed()` converts typed turns to provider format
5. **Provider call** → The appropriate provider adapter executes the API call
6. **Transcript commit** → Response committed through `TranscriptManager`
7. **UI render** → `_render_active_tail` projects the committed transcript to the Tk widget

Key invariants:
- All send paths (manual, Bridge Step, Bridge Auto) seed through `TranscriptManager`
- Seed turns are read-only; old turns are never re-committed as new turns
- The legacy ConversationService queue spine (`_start_turn`, `_process_queue`, `_handle_message`) has been removed (Phase 6)
- WorkerSession is the sole execution model

---

## Provider Pipeline

### Model Selection

For each provider (OpenAI, Anthropic, Gemini, Ollama), ATTICUS resolves models using:

1. **Live discovery** from the provider API when credentials are available
2. **Cached last-known-good catalog** in `~/.atticus/model_cache.json`
3. **Hardcoded fallback catalog** bundled with the app

The UI displays human-readable labels where metadata exists, but ATTICUS always preserves the actual `model_id` for request execution.

### Provider Registry

`providers/registry.py` owns provider construction. The registry and capability resolution layer determine how model families map to provider behavior. Provider-family logic stays out of the UI and orchestration layers.

### Sampling Safety Envelope

Provider sampling parameters (temperature, top_p) are resolved through a safety envelope that enforces resolver exclusivity. The sampling resolver is the authoritative source; deprecated `effective_temperature()`/`effective_top_p()` helpers are scheduled for removal.

---

## Memory-Cell System

`core/memory_cells.py` contains typed memory cell definitions, a builtin registry, pack definitions, and prompt compilation logic.

Current baseline inventory: 27 builtin cells, 7 packs (including ATTICUS v6.4.1 Governance and Full Stack packs).

Provider prompts are assembled from: locked runtime cells → selected packs/cells → provider shims → operator notes → current objective.

---

## Native Qt workbench

The Qt entry point composes a settings controller, an SQLite store, session services and the window. The store remains open until the window has stopped its worker. The Tk entry point shares the same storage format and execution contracts.

| State or responsibility | Owner and lifetime |
|---|---|
| Persistent defaults and credentials | `SettingsController` loads a `ProgramSettings` snapshot through the configuration store and existing credential policy. Save validates the draft and reports persistence failures. The configuration file and keyring can succeed or fail separately. |
| Run-only settings | Apply accepts a draft into the process's settings controller. A later Cancel discards edits made since the last successful Apply or Save. |
| Selected session | `SessionWorkspace` uses the selected SQLite session ID to recover its objective and memory pack and keeps composer drafts by session ID. Global settings edits preserve these session-specific values. |
| Presentation and actions | The window composes `ConversationPane` and `WorkbenchActions`. The pane presents transcript, pending stream and composer. Actions bind menus, controls and shortcuts to shared operations. |
| Active turn | `ManualTurns` takes the effective settings and typed committed history at dispatch. Shared mission and adapter factories construct the worker inputs. `WorkerSession` executes the request off the GUI thread through `ProviderTurnAdapter` and the selected provider's adapter. |
| Transcript and usage | A Qt timer drains worker events. Streamed text appears in a separate preview. The shared conversation service commits the authoritative response and the turn controller records usage. Interrupted streams retain available partial text. Markdown export reads the full saved session and filters internal turns. |

### Settings state

```mermaid
flowchart TD
    A["Accepted settings"] -->|Open editor| D["Editable draft"]
    D -->|Cancel| A
    D -->|Apply succeeds| A
    D -->|Save| S["Credential and configuration stores"]
    S -->|Success| A
    S -->|Failure reported| D
    A -->|Combine with selected session| E["Effective settings"]
    E -->|Dispatch one turn| R["Request snapshot"]
```

In Qt, `ManualTurns` projects the active worker's busy state into actions. This keeps stop and session switching tied to the same worker that receives the command.

### Action inventory

| IDs | Availability |
|---|---|
| `session.new`, `settings.edit` | Available while idle. |
| `turn.send` | Requires a selected session and an enabled provider while idle. The dispatch path validates credentials, model and budget. |
| `turn.step` | Requires an idle, selected session under a compatible turn policy. Registered commands run locally. Ordinary turns validate eligible participants, starter and budget before consuming input. |
| `turn.auto` | Requires an idle, selected session in Bridge policy. The planner validates each enabled provider before the ordinary draft is saved. |
| `worker.launch` | Opens the worker setup dialog for a selected parent while the console is idle. |
| `turn.stop` | Available while a worker is active. Session switching is locked during the request. |
| `transcript.find`, `session.export` | Operate on the selected conversation. |
| `app.quit`, `help.about` | Close the desktop or display its build identity. |

### Bounded native Bridge Auto

The native action constructs one `BridgeRunPlan` for the selected session. The plan freezes the configured history window and the provider-specific adapters. It orders enabled participants by the saved order, appends other enabled providers in enum order and rotates to the starter. The hard cap is 50 turns. The planner rejects a context and turn limit that together exceed the provider history bound.

`WorkerSession` executes the rotation. Each request receives the selected seed and typed responses from previously acknowledged turns. The adapter applies the provider’s own prompt, resolved dispatch model and sampling policy. The Qt consumer checks the run, turn and provider identity, renders stream previews and saves authoritative terminal text on the database-owning thread.

The SQLite transaction updates usage totals, records the response if it has text and writes an idempotency receipt to the existing audit table. That receipt includes the model, completion status and nullable usage fields. The worker waits for acknowledgement before advancing. A failed save, unresolved boundary, incomplete response, Stop, completed stop marker, turn cap or exhausted finite budget ends the rotation. Cloud spend checks use estimated prices and reported usage. A single request can overshoot the budget before the owner receives its result.

### Detached interactive workers

The launch plan captures the parent database ID, bounded context choice, provider, model, objective and budget. The worker uses the typed executor and waits for the owner to accept each staged response and record its usage. A successful turn pauses for an operator instruction, Finish or the turn limit. Sending an instruction resumes the same worker with the typed history. The window shows accepted operator instructions alongside staged responses. Streaming previews appear separately. The headless operator-worker registry owns each run before dispatch and releases its active slot after terminal reconciliation.

SQLite records usage against the captured parent even when a run is discarded. An explicit handoff writes a visible system turn. Successful completion groups finalized responses into one internal system turn. For a highlighted passage, the lifecycle service validates the selection against the finalized response, then derives the exported text from that response. Visible handoff receipts identify the run, turn and excerpt range. A full-range selection shares its receipt with the whole response. Internal completion uses a separate receipt. The workbench permits one provider-producing run at a time.

The native launch owner verifies the exact execution instance, mission and adapter before dispatch. The terminal result commits to the ordered assistant responses. The owner checks parent, run, chunk, provider, model and turn at the event boundary. Schema 9 audit rows bind each finalized source by digest. Within one write transaction SQLite verifies the counter delta and receipt, or the handoff row and receipt. Replays reconcile the original parent without billing twice.

`services/provider_history.py` separates provider input from display and storage. It excludes private Worker completions and unverified legacy Worker labels before slicing context. Unrelated internal context and ordinary user quotations remain available. Explicit native exports carry the exact finalized selection and minimal provenance. Reopening a session checks the visible turn and source receipt again. A full response and a full-range selection share a receipt.

After a failed final save, the retained result window can retry the same delivery without invoking a provider. A separate accounting failure can leave a measurement-only pending entry. `SqliteStore.retry_worker_usage(parent_id)` retries only the counters and usage receipt. A pending or unpriced Worker charge blocks paid requests under a finite session limit. This is a guard on estimated spend.

## Transcript Management

`services/transcript_manager.py` is the **authoritative in-memory source of truth** for conversation state. The UI is a pure projection layer that renders from `TranscriptManager` state.

Key mechanisms:
- `_stream_epoch` counter prevents stale render interference during streaming
- `committed_end_mark` at `"end-1c"` prevents preview tattooing
- `get_committed_typed_turns()` provides the canonical seed for new sessions

---

## Observability

The observability spine (delivered in beta.2/b5) provides:
- **ComponentInfo registry** — in-memory component identity and metadata
- **IntrospectionService** — on-demand debug snapshots
- **Debug fingers** — metadata-only `trace_fields` logging across 24 classes
- **Ambient trace context** — `core/trace_context.py` propagated across UI, transcript manager, and worker thread boundaries

Instrumentation stages: on-demand (current) → per-turn (current) → continuous (deferred, requires performance measurement).

---

## Persistence

ATTICUS stores config, model cache, logs, and transcripts under `~/.atticus/`.

- Legacy migration from `~/.dual_llm_workbench/` is copy-based and non-destructive
- Schema version is tracked in a `schema_version` table (currently v9)
- Profile export is non-secret by default

---

## Security Boundary Notes

Full details in `SECURITY.md`. Summary:
- Secrets wrapped in `SecretStr`; raw access only through explicit getters
- Provider/business logic stays outside Tkinter
- No hidden widgets as long-term state storage
- Unsafe code runner flows remain opt-in and environment-gated
- Deny-by-default key storage: env vars → OS keyring → explicit insecure plaintext fallback
