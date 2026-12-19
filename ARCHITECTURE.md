# ARCHITECTURE.md — ATTICUS MPO

## Overview

ATTICUS is a governed multi-provider AI orchestrator with two desktop entry paths during the PySide6 migration. The architecture is intentionally layered and flat to keep imports predictable, testing practical, and provider logic separate from UI code.

Application build **v5.1.0b5** · SQLite schema **9** · Embedded framework **ATTICUS v6.4.1-HCII**. The MPO development packet specification remains 1.3.

---

## R5 Worker integrity

The local session and its receipts determine Worker ownership and spending. HTTPX byte streams are framed by LF before strict UTF-8 decoding. A failed record cannot authorize a final response. Usage remains independent of output eligibility. A SQLite savepoint preserves the writer lock during failure recovery. The same current-period charge check applies to finite paid dispatch and continuation. The original owner binds the execution before dispatch. An unresolved measurement keeps a billing-only record for its resolved database path until settlement or explicit reset, even across store replacement in the same process. It cannot restore output or survive process loss without durable storage. A reset commits the history boundary and the outstanding run IDs together in the schema-9 audit log. Retirement records contain no response, objective or charge. Only a successful reset releases the unresolved measurement and clears the transcript.

Finite paid Send, Step, Auto and Worker decisions read the shared pending ledger under its file lock and the current balance and receipts in one short SQLite transaction. An existing transaction or stale cursor cannot authorize a call. The check releases both locks before provider execution and GUI acknowledgement. It reserves no future spend. Exact rational arithmetic on the recorded decimal amounts preserves sub-cent charges. The greater of confirmed usage and the stored balance governs admission. Relative tolerance applies only to detecting a contradictory total. New catalog estimates and balance additions convert back to the existing float representation after arithmetic.

Qt Auto keeps an ordered list of immutable usage measurements for the bounded run. Before authorizing another finite paid turn, it compares the entire list with the committed receipts, including global run count, session, actor, target, sequence, provider, model, tokens, cost and completion. A failed comparison stops the run while acknowledging the saved response once. It never resaves or reconstructs a missing receipt.

### Reset and settlement boundaries

The same-process ledger for a resolved database path also coordinates active requests by session ID. A Worker acquires reset protection before admission and releases it after terminal polling reconciles the final events. A pause, a queued completion or a pending cancellation still owns the period. A failed launch releases it. A separate identity binding supports later billing and delivery checks. An old seeded plan must still match eligible history after a reset. Native Send, Step and Auto protect the period through finalization. The legacy service protects history capture through provider completion. No file lock or database transaction spans the request.

The existing clear audit row carries a unique attempt ID. If SQLite interrupts COMMIT, the store checks that exact marker in a fresh transaction. A committed reset advances the shared history generation and retires outstanding identities once. A rollback preserves the old period. If the read also fails, the store blocks history use and accounting until it can resolve the original attempt. Services with an older generation reload the bounded durable transcript before using it, including for local or unlimited requests. Recovery never repeats the deletion.

Ordinary native responses use a short same-file critical section for the existing append and usage update. A Worker settlement cannot count a partially posted turn during legacy token backfill. The database adds the ordinary delta to current committed counters, preserving independent charges and speech usage. Assistant append failure handling remains separate.

New Auto saves include a second schema-9 audit record with the receipt row ID and a digest of the measured state. It contains no text or additional charge. Finite paid admission verifies the pair, order and run identity in the current period, including after reopen. A read failure refuses the decision without permanently marking healthy data. A successful explicit clear begins a new period. Historical receipts retain their original checks.

### Launch, cancellation and terminal handoff

A Worker plan fixes inputs. Its spending decision expires at setup. The native registry reserves one execution slot, lets setup finish, then rechecks the current ledger before starting. The plan's headless session also checks its bound controller on direct start. It holds a weak owner reference only until startup. Resume checks again. Native Send, Step and Auto recheck after draft and adapter preparation. A denied start releases its guard. A busy registry refuses setup and allows a later attempt.

Closing a store does not settle a queued measurement. A live, bound run can still retain the original bill in the file ledger. Only the original attempt can match its source digest. Recovery posts usage without granting delivery or retaining source text. An explicit reset after reconciliation retires outstanding execution identities.

Default Tk and opt-in Qt acquire session ownership before reading outgoing history. A peer cannot clear or delete that ordinary session while the request is active. Stop and Close request cancellation and leave the event loop available to collect measured usage. Ordinary cancellation and failure events carry observed counts separately from output eligibility. A preview length is never a cancellation measurement. A terminal state sampled after draining is insufficient proof that the queue was empty at completion.

The legacy ConversationService streams previews while the producer is busy and reserves space for its terminal message. The synchronous provider must return before the service releases the history guard and busy flag. Only then does the service publish one result or error. A consumer can start its next turn immediately. The previous thread has no remaining ownership to release. Genuine concurrent requests remain excluded.

### Recovering a failed usage write

New ordinary and speech estimates post deltas against the current balance. Each update and its content-free `session.record_usage` marker share a transaction. An Auto marker identifies the expected receipt and digest independently of the confirmation pair. The receipt contributes its cost once. The marker detects a missing final pair without charging again. The verified floor includes new ordinary, billing-only and speech amounts, so later activity cannot cover an earlier deficit. Old balances and receipts remain as recorded.

An interrupted commit requires proof of the exact marker in a fresh snapshot. If a measurement remains unresolved, the file ledger blocks finite paid actions for that session across replacement connections. After storage recovers, `SqliteStore.retry_response_usage(session_id)` checks the marker before posting any missing bill. It never calls a provider, restores output, repeats an append or changes an Auto rejection into an acknowledgement. Unpriced or contradictory evidence requires reconciliation or an intentional reset. A transient read refusal alone creates no permanent charge.

The [roadmap](ROADMAP.md) sets the local-first direction. The R4 assessment below describes its original baseline.

## R4 architecture assessment

**Recommendation B for MPO-DEV-202, 2026-12-15.** Keep the qualified headless components. Replace individual responsibilities behind explicit, tested interfaces. The working assumption is that operators need continuous access to existing sessions and a usable desktop while Qt reaches parity. The assessment authorizes no replacement or cutover.

### Findings at the merged 5.1.0b3 baseline

- **Execution and ownership.** An import inspection of 74 Python files in core, services, providers and persistence found no direct imports of ui, Tk or Qt. WorkerSession already dispatches typed history and waits for owner acknowledgement. WorkerPlan binds the parent, chunk, provider and model. OperatorWorkerRegistry owns one native provider slot. WorkerRun reconciles usage on the store owner thread. WorkerDelivery and the schema-9 audit records bind an explicit export to its source. Keep these responsibilities and the duplicate-delivery tests. Cooperative shutdown can wait for a blocked transport. Replay of one operation across connections establishes no guarantee about two distinct simultaneous runs.
- **Desktop duplication.** At that baseline, ui/app.py had 3,258 lines and ui/qt_workbench.py had 361. The latter delegates to controllers. Size alone says little about quality. The demonstrated problem was two independent definitions of parent ownership, completion and transcript export. Legacy Tk callbacks followed selection, while the native path retained the original parent. Keep the small Tk compatibility fix until the migration is accepted. Move shared operations out of callbacks one at a time.
- **Provider contract.** Only Ollama overrides the packet execution methods on BaseProvider. ProviderTurnAdapter also supports the three cloud SDK paths and reads mutable last-call measurements. R4 reproduced preview promotion after invalid records and whitespace loss in Gemini. Preserve transports behind a per-call result carrying validated terminal state, exact text, usage, identity and cancellation. Replace the mutable measurement channel after parity tests for each transport. Never infer success from a preview.
- **State and recovery.** Storage, screen visibility, ordinary export and provider input have different audiences. R4 reproduced disclosure through Tk files even when normal rendering hid the rows. Preserve the original transcript and verify provenance before projecting it. Where schema 9 lacks provenance, labels can still misclassify legacy content. Treat the label fallback as transitional. The owner can inspect history locally. Private content must never become implicit provider context.
- **Accounting.** A missing or nonnumeric cost bypassed a finite paid limit. Negative pending usage could reduce an existing total. R4 validates measurements separately, checks current and resulting totals, and compares pending and posted records. Invalid evidence remains visible for diagnosis. Scanning the current accounting history costs time proportional to its length. No large-profile benchmark or concurrent reservation protocol was qualified. An entirely unwritable store can preserve evidence only in process memory.
- **Remaining risk.** ConversationService._commit_turn remembers ordinary turns before append and catches a write failure. ManualTurns._commit_result saves a response and totals separately. Worker handoff checks a durable transaction before memory projection. The difference is observable in source. The extent of divergence after a crash is unmeasured. Propose MPO-DEV-206 as a separate fault-injection packet for failed writes, reopen, retries and receipt equality on ordinary Send and Step before any wider refactor.
- **What the tests establish.** The prior suite passed while additional tests still reproduced defects. The R4 suite exercises actual mocked requests, malformed streams, owner callbacks, menu output bytes, SQLite fault injection and restart. Keep those observations as acceptance tests for each implementation. A green suite cannot settle real-provider behavior, physical desktop usability, or recovery from lost storage.

### Future compatibility and migration choices

Preserve schema 9, source commitments and the headless state machine directly. Refactor delivery and budget policy into shared services behind the existing desktop actions. A prospective replacement for ordinary turn persistence should make the response, usage and operation identity atomic and recoverable before changing either desktop. Preserve adapter implementations behind a revised result interface. Retire duplicated Tk controllers and deprecated loop shims only after all remaining consumers, profiles, installer paths and operator workflows have verified equivalents.

- **Desktop.** Qt already supports detached workers and bounded rotation. MPO-DEV-203 should compare one missing workflow per increment. MPO-DEV-204 covers physical Windows and separately authorized live calls. MPO-DEV-205 needs a cutover rehearsal, existing-data readback, a rollback path and an operator decision before changing the default.
- **Models and privacy.** Multiple providers, model settings and rotation exist. Capability flags and advisory routing do not validate an arbitrary assignment. Ollama supports local inference, but validate_provider_connection also accepts remote HTTP(S) endpoints. A zero price cannot establish local execution. Require explicit network permission, model provenance, resource limits and a fail-closed capability check for future routing. Hugging Face model loading, runtime support and licensing require separate evaluation.
- **Artifacts and computation.** Turn text and ProviderResult.text cannot specify media types, ownership, retention or artifact access. Before multimodal I/O, scientific jobs, Personality Engine work or simulation orchestration, define typed artifacts with provenance and explicit transfer permissions. Evaluate deterministic replay, isolation, dependency ordering, deadlines and cancellation across jobs. No integration was attempted.
- **Concurrency.** Keep single admission until a proposed multi-run scheduler demonstrates atomic budget reservations across independent runs, reconciliation of unknown charges, fair cancellation, and restart safety under competing writers. Binding network trust to provider names, embedding binary data in prose, changing stored identity semantics, or retiring Tk before data parity would be expensive to undo.

### Comparison under the same acceptance requirements

| Criterion | A · Continue repairs | B · Replace in increments | C · Reconstruct from scratch |
|---|---|---|---|
| Correctness | Closes individual failures, divergent paths remain | One invariant tested across both paths | Re-establish every invariant from a behavioral reference |
| Reliability | Existing recovery plus local patches | Retain proven replay and qualify each new failure boundary | Rebuild shutdown, replay and recovery together |
| Maintainability | Parallel policies accumulate | Shared contracts reduce duplication, adapters add transition work | Simpler target possible, two systems to support during transition |
| Migration risk | Small immediate change | Bounded by one reversible workflow | Full parity and switchover required |
| Existing data | Same reader and schema | Keep reader, compare stored results after each change | Independently prove migration, reopening and rollback |
| Regression risk | Hidden path differences persist | Test old and new paths against the same fixtures | Broad exposure to undocumented behavior |
| Engineering effort | Low per patch, recurring audits | Interface, parity and migration work per subsystem | New runtime, UI, adapters, installer and migration work |
| Extensibility | Constrained by existing text and usage channels | Evolve typed interfaces independently | Broad design freedom, unproved compatibility |
| Time to useful operation | Immediate repairs on current desktop | Current desktop usable throughout migration | Depends on delivering a usable replacement slice |
| Verification per increment | Strong for a specific reproducer | Compare requests, receipts and displays after each change | Unit checks early, end-to-end parity later |

Use A for a maintenance-only horizon if product scope stops expanding. Reconsider C if bounded trials demonstrate that a retained interface prevents a required invariant, and resources exist for parallel operation, verified data migration and rollback. Current evidence supports keeping the working runtime while removing duplicated decisions. There is no measured schedule or cost estimate.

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
