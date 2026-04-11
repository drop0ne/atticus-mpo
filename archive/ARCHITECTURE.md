# ARCHITECTURE.md — ATTICUS

## Overview

ATTICUS is a governed multi-provider AI orchestrator with a Tkinter desktop operator console. The current architecture is intentionally layered and flat to keep imports predictable, testing practical, and provider logic separate from UI code.

## Package structure

```
atticus/
├── main.py
├── core/
│   ├── types.py
│   ├── errors.py
│   ├── logging_config.py
│   ├── env_diagnostics.py
│   └── memory_cells.py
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
│   └── registry.py
├── plugins/
│   ├── base.py
│   ├── registry.py
│   └── builtins/
├── services/
│   ├── conversation_service.py
│   ├── orchestrator.py
│   └── viewmodel.py
├── ui/
│   ├── app.py
│   └── settings_dialog.py
└── tests/
```

## Layer responsibilities

| Layer | Responsibility | Notes |
|---|---|---|
| `core/` | Types, errors, logging, environment diagnostics, memory cells | No provider or UI networking logic |
| `persistence/` | Config, path migration, SQLite session storage | Canonical runtime path is `~/.atticus/` |
| `providers/` | Provider adapters, registry, model catalogs, capability resolution | Live/cache/fallback model selection happens here |
| `plugins/` | Plugin abstractions and builtins | Unsafe tools stay default-off |
| `services/` | Orchestration, transcript state, viewmodel assembly, routing | No Tk widgets |
| `ui/` | Tkinter operator console | Renders state and dispatches actions only |

## Five practical runtime concerns

1. **Provider polymorphism**
   - ATTICUS routes provider creation through a registry/factory
   - capability resolution determines which provider subclass/behavior is appropriate

2. **Model catalogs**
   - each provider resolves models through a structured catalog service
   - preferred/previous/legacy buckets keep dropdowns operator-readable
   - live discovery is enriched by cached/fallback metadata when known

3. **Memory-cell prompt compilation**
   - provider prompts are assembled from locked runtime cells, selected packs/cells, provider shims, operator notes, and the current objective
   - ATTICUS v6.4.1 governance/full-stack packs are available in the current baseline

4. **Operator state**
   - the viewmodel collects UI state into typed config/orchestrator state
   - provider participation can be explicitly enabled/disabled
   - environment diagnostics are visible from the UI

5. **Persistence**
   - ATTICUS stores config, model cache, logs, and transcripts under `~/.atticus/`
   - legacy workbench path migration is copy-based, not destructive

## Model selection pipeline

For OpenAI, Anthropic, and Gemini:
1. try live provider discovery when credentials are present
2. fall back to cached last-known-good catalog
3. fall back to bundled structured defaults

The UI displays human-readable labels where metadata exists, but ATTICUS always preserves the actual `model_id` for request execution.

## Factory / registry model

`providers/registry.py` owns provider construction. The registry and capability resolution layer determine how model families map to provider behavior. This avoids pushing provider-family logic into the UI or the orchestration layer.

## Memory-cell system

`core/memory_cells.py` contains:
- typed memory cell definitions
- builtin registry
- pack definitions
- prompt compilation logic

The current baseline includes 27 builtin cells and 7 packs, including ATTICUS 6.4.1 governance/full-stack packs.

## Security boundary notes

- secrets are wrapped in `SecretStr`
- provider/business logic remains outside Tkinter
- no hidden widgets are used as long-term state storage
- unsafe code runner flows remain opt-in and environment-gated
