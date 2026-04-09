# CODEBASE_STACK_LOG.md

Contributor-facing logic-flow and stack map for ATTICUS.

Purpose:
- give new contributors a fast mental model of the live codebase
- explain the top-down stack and the main runtime flow
- clarify where recent trace/observability work sits

---

## 1) Top-down codebase stack

```text
┌──────────────────────────────────────────────────────────────┐
│                        OPERATOR SURFACE                      │
│                      Tkinter Desktop UI                      │
│                    ui/app.py, settings_dialog.py             │
└──────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────┐
│                    VIEW / CONTROL LAYER                      │
│         ViewModel, control flow, session/run-state glue      │
│                     services/viewmodel.py                    │
└──────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────┐
│                 ORCHESTRATION / SERVICE LAYER                │
│ conversation_service.py                                      │
│ transcript_manager.py                                        │
│ orchestrator.py                                              │
│ loop / routing / dispatch / cost / export / controllers      │
└──────────────────────────────────────────────────────────────┘
                              │
               ┌──────────────┼──────────────┐
               ▼              ▼              ▼
┌────────────────────┐ ┌────────────────┐ ┌────────────────────┐
│   PROVIDER LAYER   │ │   PLUGIN LAYER │ │  MEMORY-CELL LAYER │
│ openai / anthropic │ │ builtins       │ │ compile prompts    │
│ gemini / ollama    │ │ registry/base  │ │ packs / cells      │
│ model catalogs     │ │                │ │                    │
└────────────────────┘ └────────────────┘ └────────────────────┘
               │              │              │
               └──────────────┴──────┬───────┘
                                     ▼
┌──────────────────────────────────────────────────────────────┐
│                        CORE LAYER                            │
│ types, logging, trace_context, env diagnostics, profiles,    │
│ results, session runtime primitives                          │
└──────────────────────────────────────────────────────────────┘
                                     │
                                     ▼
┌──────────────────────────────────────────────────────────────┐
│                     PERSISTENCE LAYER                        │
│ sqlite_store.py / config_store.py / migrations.py            │
│ model cache / session transcripts / config under ~/.atticus/ │
└──────────────────────────────────────────────────────────────┘
```

---

## 2) Package map

```text
atticus/
├── main.py
├── core/
│   ├── types.py
│   ├── errors.py
│   ├── logging_config.py
│   ├── env_diagnostics.py
│   ├── memory_cells.py
│   └── trace_context.py
├── persistence/
│   ├── config_store.py
│   ├── migrations.py
│   ├── path_migration.py
│   └── sqlite_store.py
├── providers/
│   ├── base.py
│   ├── model_catalog.py
│   ├── openai_provider.py
│   ├── anthropic_provider.py
│   ├── gemini_provider.py
│   ├── ollama_provider.py
│   └── registry.py
├── plugins/
│   ├── base.py
│   ├── registry.py
│   └── builtins/
├── services/
│   ├── conversation_service.py
│   ├── orchestrator.py
│   ├── transcript_manager.py
│   ├── viewmodel.py
│   └── related controllers/services
├── ui/
│   ├── app.py
│   └── settings_dialog.py
└── tests/
```

---

## 3) Runtime flow

```text
Operator click / UI action
        │
        ▼
ui/app.py
  - gathers current config
  - starts session/send path
  - manages transcript view
        │
        ▼
services/conversation_service.py
  - owns transcript/session operations
  - dispatches provider turns
  - bridges runtime behavior
        │
        ├──────────────► services/transcript_manager.py
        │                 - pending stream state
        │                 - renderable turn projection
        │
        ▼
core/session.py / WorkerSession
  - worker thread boundary
  - provider-backed execution
  - result/turn lifecycle
        │
        ▼
providers/*
  - concrete provider adapters
  - model-specific execution
        │
        ▼
persistence/sqlite_store.py
  - durable session/transcript/config state
        │
        ▼
ui/app.py
  - re-renders transcript
  - updates state/cost/session UI
```

---

## 4) Trace / observability spine

```text
UI entry points
  └─ bind_trace(...)
       │
       ▼
Conversation / transcript lifecycle
       │
       ▼
WorkerSession.start()
  └─ capture caller trace
       │
       ▼
Worker thread _run()
  └─ restore + enrich trace context
       │
       ▼
Turn/session completion logs
TranscriptManager stream logs
```

Current intent:
- trace is ambient and ephemeral
- trace does not change persistence schema
- trace should not require waterfall method-signature changes
- trace should stay low-noise and boundary-focused

---

## 5) Mental model

```text
ATTICUS
= Desktop operator console
+ Typed orchestration/services
+ Provider adapter registry
+ Prompt/memory-cell compiler
+ SQLite-backed session persistence
+ Guardrails / diagnostics / observability
```

---

## 6) Contributor reading order

Recommended first-pass reading sequence:
1. `README.md`
2. `ARCHITECTURE.md`
3. `ui/app.py`
4. `services/conversation_service.py`
5. `services/transcript_manager.py`
6. `core/session.py`
7. `core/trace_context.py`
8. `providers/registry.py`
9. `persistence/sqlite_store.py`
10. `tests/`

---

## 7) Practical contributor notes

- UI should render and dispatch, not own provider/business logic.
- Service boundaries should stay typed and testable.
- Provider-specific logic should remain in adapters/registry, not spread into UI.
- Persistence changes are high-risk and should stay explicit.
- Observability should prefer boundary logging over spam.
- New work should preserve the layered structure rather than tunnel across it.

---

## 8) Current maturity snapshot

```text
Foundation:        solid
UI shell:          solid
Provider adapters: solid
Persistence:       guarded
Transcript stack:  hardened
Trace spine:       minimum spine established
Next phase:        class-by-class debug finger expansion
```

This file is intentionally operational rather than exhaustive. It exists to help contributors understand the program logic flow quickly before they start making changes.
