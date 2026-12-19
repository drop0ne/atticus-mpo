# ATTICUS MPO

ATTICUS is a governed desktop orchestrator for multi-provider AI workflows. It lets an operator run individual or bridged conversations across OpenAI, Anthropic, Gemini and local Ollama, reload SQLite sessions, and compile provider prompts from memory cells. The PySide6 workbench supports manual sends, single-step rotation, bounded Bridge Auto conversations and operator-launched worker windows. The original desktop console also supports speech.

**Application build** v5.1.0b5 · **Embedded framework** ATTICUS v6.4.1-HCII · **SQLite schema** v9. Development targets the `release-candidate` branch.

**Development priority** — Make local project state authoritative and keep external processing optional. This is a [roadmap goal](ROADMAP.md), and current provider configurations can use remote endpoints.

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

Development and full regression testing target **standard 64-bit CPython 3.15.2** (see `.python-version`). The package runtime floor is Python 3.11. Ruff and mypy continue to check the 3.11 language level.

### Windows PowerShell 5.1 or later

Install Git and standard x64 CPython 3.15.2 with Tcl/Tk, pip and the Python launcher. In your ATTICUS checkout, run these commands one at a time. The installer uses its own checkout even when called by full path from another directory.

```powershell
.\install_atticus_windows_requirements.cmd --dev
if ($LASTEXITCODE -ne 0) { throw "ATTICUS setup failed. See the error above." }
.\.venv\Scripts\python.exe main.py --qt
```

For desktop use, omit `--dev`. Both modes install the provider SDKs, Qt and the secure keyring integration. Development mode also installs pytest, Ruff and mypy. Run the same installer again to check or repair dependencies in the same environment. It prints the selected executable and saves pip's installation report in `.venv\install-report.json`. For a complete package inventory use `.\.venv\Scripts\python.exe -m pip freeze --all`.

Setup creates `.venv` alongside `main.py`. It also accepts an isolated environment created there with the standard 3.15.2 `venv` module. If it reports a different interpreter, install the exact x64 release and check `py -3.15 --version`. If it rejects an existing directory or redirected environment, preserve it and run setup in a separate clean ATTICUS checkout. Application data remains under your user profile.

### Linux and macOS development

From the repository root using a CPython 3.15.2 installation with Tk:

```sh
python3.15 -c 'import sys; assert sys.version_info[:3] == (3, 15, 2)'
python3.15 -m venv .venv
.venv/bin/python -m pip install -e '.[qt,secure,dev]'
.venv/bin/python -m pip check
.venv/bin/python main.py --qt
```

## Run the PySide6 workbench

An installed console script also accepts `atticus --qt` or `workbench --qt`. The Qt extra installs the PySide6 modules used by the workbench.

Select a saved session or create one. **Send** uses the provider selected in the workbench. **Bridge Step** starts with the configured starter and rotates through eligible providers. It can continue a saved conversation with the composer empty. These operations use the selected session's objective and memory pack. For **Bridge Auto**, open **Tools → Settings** and choose the participants, starter, order and turn limit (1–50). Auto requires Bridge policy. Enter a first message, or leave the composer empty to continue a saved conversation. Each run begins with the configured starter. Stop interrupts the current request. A completed turn containing a standalone configured stop phrase or `[[DONE]]` ends the run. A finite spend limit uses reported usage and estimated prices. A single request can exceed it before usage arrives.

For a detached task, select its parent conversation and choose **Run → Launch worker**. Enter the objective, choose the provider and model, and set the turn limit. Parent-history inclusion is optional. The worker pauses between completed responses so you can give another instruction or finish. In the worker history, select a completed response and highlight the passage you want. **Send to Main Chat** copies that passage to the original parent. With no highlight it sends the selected response, or the latest complete response if no row is selected. **Finish** saves a successful worker summary as an internal turn containing the finalized responses. **Cancel & Discard** keeps reported usage and any earlier explicit handoffs. One provider-producing run can be active at a time in Qt.

Markdown export includes that session's saved, visible turns regardless of the display filter.

Open Settings to configure providers, model IDs, credentials, prompts and turn options. **Apply** uses your edits for the current run. **Save** writes the settings through ATTICUS's existing configuration and credential stores for use after restart. A blank key field keeps the configured key. If a save reports a problem, keep the dialog open to correct it and retry.

Check the build in **Help → About** or run `atticus --version` from the project environment.

### Full orchestration console

On Windows run `.\.venv\Scripts\python.exe main.py` for the Tk console, including Bridge Step/Auto, worker missions, TTS, JSONL export and persistent settings. On Linux or macOS use `.venv/bin/python main.py`. The installed `atticus` and `workbench` commands also default to Tk.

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
