# ATTICUS MPO

ATTICUS is a governed desktop orchestrator for multi-provider AI workflows. It lets an operator run individual or bridged conversations across OpenAI, Anthropic, Gemini and local Ollama, reload SQLite sessions, and compile provider prompts from memory cells. The PySide6 session workbench is available for manual conversations. The original desktop console also supports Bridge Auto, worker windows and speech.

**Application baseline** v5.0.1 · **Embedded framework** ATTICUS v6.4.1-HCII · **SQLite schema** v9. Development targets the `release-candidate` branch.

## Documentation

The operator maintains the project guides, rebuild plan and verification notes in the [MPO project documentation on Google Drive](https://drive.google.com/drive/folders/1ZD33_QxpNga8q6lb0INqJSwET3vA-qyc). Access is restricted to approved readers.

For a public guide to the code, release records and contributor instructions, see the [repository index](INDEX.md). Installation and launch commands follow below.

---

## Features

- **Multi-provider support:** OpenAI, Anthropic, Gemini, and Ollama through polymorphic adapters
- **Structured model catalogs** with human-readable labels, generation buckets, capability metadata, and a live → cache → fallback resolution chain
- **Provider participation control** — operators enable or disable providers at runtime
- **Memory-cell prompt compilation** — 27 builtin cells, 7 packs (including ATTICUS governance/full packs)
- **WorkerSession execution model** — headless-capable session orchestration with typed turn handling
- **Sampling safety envelope** — resolver-based parameter enforcement
- **Observability spine** — ComponentInfo registry, IntrospectionService, debug snapshots, ambient trace context
- **Environment diagnostics** from Help → Environment… to verify interpreter, venv, pip, and packages
- **Governed development process** — Jake sets scope and makes release decisions, the ChatGPT teammate prepares packets, and the designated ChatGPT coding workspace is the sole repository writer.

---

## Install

```bash
python -m venv .venv
source .venv/bin/activate         # Linux/macOS
# .\.venv\Scripts\Activate.ps1    # Windows PowerShell

pip install -e .
pip install -e '.[dev,qt]'  # development and both desktop test paths
pip install -e '.[secure]'
```

### Python Compatibility

ATTICUS targets **Python 3.11+** as its floor. The codebase, tooling, and type-checking all target `py311`. Newer Python releases are supported but not required; stable compatibility across provider SDKs (`openai`, `anthropic`, `google-genai`) takes priority over chasing the newest interpreter.

## Run the PySide6 workbench

From the repository root on Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[qt]"
.\.venv\Scripts\python.exe main.py --qt
```

On Linux or macOS, use `.venv/bin/python` for the install and launch steps. An installed console script also accepts `atticus --qt`. The Qt extra installs the PySide6 modules used by the workbench.

Select a saved session or choose **New session**, pick a provider and send a message. **Provider settings** lets you enable Ollama, change a model or prompt, or enter a key for this run. At startup the workbench reads the existing ATTICUS configuration and supported environment variables. It shares the existing transcript database with the original console. Markdown export includes the selected session's saved, visible turns, regardless of the display filter.

### Full orchestration console

Run `python main.py` or the installed `atticus` command for the Tk console, including Bridge Step/Auto, worker missions, TTS, JSONL export and persistent settings. The Windows dependency installer at the repository root targets this console. Use the Qt instructions above to install the optional workbench.

---

## Provider Support

### OpenAI
- Structured catalog with preferred, previous, and legacy buckets
- Preferred defaults favor current GPT-5 family models compatible with the current adapter path
- Some provider-valid models may be hidden or demoted if ATTICUS cannot use them reliably

### Anthropic
- Structured catalog with preferred, previous, and legacy buckets
- Current preferred defaults center on Claude 4.6 / Haiku 4.5
- Modern Anthropic families use provider-side sampler guards where needed

### Gemini
- Structured catalog with preferred, preview, and previous buckets
- Requires the official `google-genai` package in the active ATTICUS environment
- Preview entries are clearly labeled when exposed

### Ollama
- Local-first inference through the Ollama provider adapter
- Speaker labels, TTS helpers, bridge rotation, and plugin input all include Speaker.OLLAMA

---

## How Model Selection Works

For each provider, ATTICUS resolves models using: live discovery → cached catalog → hardcoded fallback.

ATTICUS stores the real provider model ID internally and shows human-readable display names in the UI. A model being valid at the provider does not automatically make it an ATTICUS default — models may be hidden, demoted, or warned on if they are preview/experimental, legacy, incompatible with the current adapter path, or subject to parameter restrictions not yet generalized in the UI.

---

## Provider Participation

Operators can enable or disable providers independently. Runtime loops only include providers that are both enabled by the operator and configured with usable credentials. If the selected starter provider is disabled, ATTICUS warns instead of silently rerouting.

---

## Memory Cells and Packs

ATTICUS compiles provider prompts from typed memory cells plus operator-entered notes and the current objective. Use **Preview prompts** to inspect compiled prompt packets.

---

## Security Posture

- API keys wrapped in `SecretStr`; denied-by-default for disk persistence unless keyring or explicit insecure plaintext mode is enabled
- No-secret-leakage policy across repr/str/logging/export surfaces
- Unsafe code execution off by default with dual gate (UI + env var)

Full details in `SECURITY.md`.

---

## Known Limitations

- Some provider-valid models may be excluded from normal catalogs if the current adapter path does not support them cleanly
- Live desktop/provider verification still requires operator-run smoke testing with real keys
- Gemini requires `google-genai` in the active ATTICUS runtime environment
- Settings UI functional but needs reorganization (tracked in `ROADMAP.md`)

Full details in `KNOWN_ISSUES.md`.

---

## Development Process

Jake directs development through a ChatGPT engineering teammate and a designated coding workspace. The teammate prepares source-grounded work packets. The workspace implements the authorized scope and records tests, diff review and acceptance evidence.

| Document | Purpose |
|----------|---------|
| `INDEX.md` | **Start here** — master entry point, doc map, role table |
| `DEV_LIFECYCLE.md` | Engineering rules, gates, protected surfaces |
| `ORCHESTRATION.md` | Development governance, packet schema and review process |
| `ROADMAP.md` | Current status, backlog, deferred tracks |
| `KNOWN_ISSUES.md` | Open debt, test failures, verification gaps |
| `ARCHITECTURE.md` | Code structure, layers, runtime flow |
| `DECISIONS.md` | Historical decision log |
| `WORK_LOG.md` | Consolidated work history |
