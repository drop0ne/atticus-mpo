# Atticus

Atticus is a governed desktop orchestrator for multi-provider AI workflows. It combines a Tkinter operator console with typed provider adapters, structured model catalogs, memory-cell prompt compilation, persistence, and guardrails for safe runtime control.

## Current scope

Atticus is no longer just a Dual LLM Workbench migration. The current alpha provides:
- **OpenAI, Anthropic, and Gemini** provider support through polymorphic adapters
- **Structured model catalogs** with human-readable labels, generation buckets, capability metadata, and a **live → cache → fallback** resolution chain
- **Provider participation control** so operators can enable or disable providers in runtime loops
- **ATTICUS v6.4.1 memory cells** with **27 builtin cells** and **7 packs**, including ATTICUS governance/full packs
- **Environment diagnostics** from **Help → Environment…** to verify the active interpreter, venv, pip, and package availability
- **Prompt compilation** built from memory cells, provider shims, operator notes, and the current objective

## Python compatibility policy

Atticus intentionally targets **Python 3.11+** as its floor.

Why 3.11 is the floor:
- the codebase and tooling already target `py311`
- type-checking, packaging, and dependency support are stable in the 3.11–3.13 range
- the current feature set does not require the newest Python release to function correctly

Why Atticus is not pinned to the newest Python by default:
- newer Python releases can introduce dependency and packaging churn without meaningfully improving this specific desktop orchestrator
- stable compatibility across the provider SDKs (`openai`, `anthropic`, `google-genai`) matters more than chasing the newest interpreter

## Install

```bash
python -m venv .venv
source .venv/bin/activate         # Linux/macOS
# .venv\Scriptsctivate         # Windows PowerShell

pip install -e .
pip install -e '.[dev]'
pip install -e '.[secure]'
```

## Update the correct environment

Use the project update scripts in the repository root:
- `update_atticus_deps.ps1`
- `update_atticus_deps.bat`

These scripts are intended to update the ATTICUS runtime environment rather than an arbitrary global Python install. After updating, use **Help → Environment…** to confirm the active interpreter and package state.

## Run

```bash
python main.py
# or, after install:
atticus
```

## Provider support

### OpenAI
- Structured catalog with preferred, previous, and legacy buckets
- Preferred defaults favor current GPT-5 family models that are compatible with the current adapter path
- Some provider-valid models may still be hidden or demoted if ATTICUS cannot use them reliably with its current adapter path

### Anthropic
- Structured catalog with preferred, previous, and legacy buckets
- Current preferred defaults center on Claude 4.6 / Haiku 4.5
- Modern Anthropic families use provider-side sampler guards where needed

### Gemini
- Structured catalog with preferred, preview, and previous buckets
- Gemini requires the official `google-genai` package in the active ATTICUS environment
- Preview Gemini entries are clearly labeled when exposed

## How model selection works

For each provider, ATTICUS resolves models using:
1. **live discovery** from the provider API when credentials are available
2. **cached last-known-good catalog** in `~/.atticus/model_cache.json`
3. **hardcoded fallback catalog** bundled with the app

ATTICUS stores the real provider model ID internally and shows human-readable display names in the UI where supported.

A model being valid at the provider does **not** automatically mean it is a normal ATTICUS default. ATTICUS may hide, demote, or warn on models that are:
- preview/experimental
- legacy
- incompatible with the current adapter path
- subject to parameter restrictions not yet generalized in the UI

## Provider participation

Operators can enable or disable OpenAI, Anthropic, and Gemini independently. Runtime loops only include providers that are both:
- enabled by the operator
- configured with usable credentials

If the selected starter provider is disabled, ATTICUS warns instead of silently rerouting.

## Memory cells and packs

ATTICUS compiles provider prompts from typed memory cells plus operator-entered notes and the current objective.

Current builtin inventory:
- **27 builtin cells**
- **7 packs**
- includes **ATTICUS 6.4.1 — Governance** and **ATTICUS 6.4.1 — Full Stack** packs

Use **Preview prompts** to inspect compiled prompt packets.

## Environment diagnostics

Use **Help → Environment…** to inspect:
- Python executable and version
- virtual environment path
- pip executable and version
- ATTICUS package version
- package availability for `openai`, `anthropic`, `google-genai`, `keyring`, `pytest`, `mypy`, and `ruff`

This is the fastest way to diagnose cases where the GUI and the update script are using different Python environments.

## Security posture

- API keys are wrapped in `SecretStr`
- keys are denied-by-default for disk persistence unless keyring or explicit insecure plaintext mode is enabled
- no-secret-leakage policy applies to repr/str/logging/export surfaces
- unsafe code execution remains off by default

## Known limitations

- some provider-valid models may still be excluded from normal catalogs if the current ATTICUS adapter path does not support them cleanly
- OpenAI GPT-5.2 pro / Responses-first behavior should be treated cautiously until fully live-verified in the current adapter path
- Gemini requires `google-genai` in the active ATTICUS runtime environment
- live desktop/provider verification still requires operator-run smoke testing with real keys

## Development process

ATTICUS uses a three-model engineering pipeline (Claude, ChatGPT, Gemini) with strict role separation. See:

- **`DEV_LIFECYCLE.md`** — Engineering process, gate requirements, and rules for AI models working on this codebase
- **`ROADMAP.md`** — Planned future work, current status, and how to add new items
- **`KNOWN_ISSUES.md`** — Current known issues and active verification items
- **`ARCHITECTURE.md`** — Structural overview
- **`DECISIONS.md`** — Historical decision log
