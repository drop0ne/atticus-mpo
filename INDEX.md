# ATTICUS MPO — Documentation Index

**Use this index to find the project guides and the documentation for this revision of the code.**

ATTICUS MPO is a governed desktop orchestrator for multi-provider AI workflows, built in Python with a native PySide6 session workbench and the full Tkinter orchestration console. For setup, see README.md. It combines typed provider adapters, structured model catalogs, memory-cell prompt compilation, persistence, and guardrails for safe runtime control.

Current baseline: **v5.1.0b2** — Framework: **ATTICUS v6.4.1-HCII**

## Where to read and update documentation

| If you need to… | Use |
|-----------------|-----|
| Read or update the current operator guides, migration plan, verification notes or project handoffs | The restricted [MPO project documentation on Google Drive](https://drive.google.com/drive/folders/1ZD33_QxpNga8q6lb0INqJSwET3vA-qyc) |
| Install the app, launch a console or configure a provider | The [README](README.md) for the revision you are running |
| Understand a provider interface or change runtime behavior | The [provider contract](core/provider_contract.py), [architecture](ARCHITECTURE.md), and corresponding [tests](tests/) |
| Review the terms, security practices, or development rules that apply to a checkout | The [license](LICENSE), [security guide](SECURITY.md) and [development lifecycle](DEV_LIFECYCLE.md) |
| Trace a released change or earlier decision | The [work log](WORK_LOG.md), [decision log](DECISIONS.md) and [archive](archive/) |

Maintain new working documentation in the Drive folder. When a change affects public installation steps, interfaces, security guidance or release records, update the relevant repository material with the code change. Cite the commit or pull request in Drive so readers can match guidance to the implementation. Keep private source material within its authorized audience.

---

## Reading Order

If you are an AI model or human contributor joining this project, read in this order:

| Order | Document | Purpose |
|-------|----------|---------|
| 1 | **INDEX.md** (this file) | Orientation, doc map, roles |
| 2 | **DEV_LIFECYCLE.md** | Engineering rules, gates, protected surfaces |
| 3 | **ORCHESTRATION.md** | Development governance, packet format and audit workflow |
| 4 | **ROADMAP.md** | Current status, backlog, deferred tracks, how to add work |
| 5 | **KNOWN_ISSUES.md** | Open debt, test failures, active verification items |
| 6 | **ARCHITECTURE.md** | Code structure, layers, runtime flow |
| 7 | **README.md** | Project description, install, run, provider support |
| 8 | **DECISIONS.md** | Historical decision log (consult as needed) |
| 9 | **WORK_LOG.md** | Consolidated work history (consult as needed) |

---

## Document Map

### Governance (rules for all workers)

| Document | Content | Update Frequency |
|----------|---------|------------------|
| `DEV_LIFECYCLE.md` | Sprint scaffold, gate requirements, protected surfaces, epistemic discipline | Updated when process rules change |
| `ORCHESTRATION.md` | Operator and ChatGPT development roles, packet lifecycle, scope authorization and handoff schema | Updated when governance structure changes |
| `VERSIONING.md` | Version surfaces, increment policy, builder checklist | Updated when versioning policy changes |
| `SECURITY.md` | Secret handling, key storage, logging safety, runtime paths | Updated when security posture changes |

### Project State (current truth)

| Document | Content | Update Frequency |
|----------|---------|------------------|
| `README.md` | Project description, install, run, provider support, known limitations | Updated each release |
| `ARCHITECTURE.md` | Package structure, layer responsibilities, runtime flow, provider pipeline | Updated when architecture changes |
| `ROADMAP.md` | Completed stages, planned work, deferred tracks, pipeline phase | Updated each sprint |
| `KNOWN_ISSUES.md` | Open debt, test failures, verification gaps, gate summary | Updated each sprint |

### History (reference material)

| Document | Content | Update Frequency |
|----------|---------|------------------|
| `DECISIONS.md` | Append-only engineering decision log | Append when decisions are made |
| `WORK_LOG.md` | Consolidated record of all completed sprints, recovery phases, and migrations | Append after each sprint closes |

### Templates (for new work)

| Template | Use |
|----------|-----|
| [Current packet template](templates/PACKET_TEMPLATE.md) | Validatable MPO v1.3 draft for new work |
| [Historical packet template v1.2](templates/PACKET_TEMPLATE_v1_2.md) | Read older assignments and packet fields |
| `templates/BUILD_PACKET_TEMPLATE.md` | Handoff brief for the designated ChatGPT coding workspace |
| `templates/REVIEW_APPEND_TEMPLATE.md` | Reviewer note format |
| `templates/WORK_LOG_ENTRY_TEMPLATE.md` | Format for logging completed work |

---

## Role Table

| Role | Project responsibility |
| --- | --- |
| Jake, operator | Sets scope, priorities, merge authorization and release decisions. |
| ChatGPT engineering teammate | Read-only repository analysis, test intake, packet preparation, handoffs and evidence review. |
| Designated ChatGPT coding workspace | Sole repository writer. Implements the authorized packet, runs tests, reviews the diff and records delivery. |

The December 3, 2026 working agreement superseded earlier development role bindings. [Historical packets](archive/packets/) retain their original contributors and votes.

---

## How New Work Enters the System

1. The teammate matches Jake’s requested outcome to the backlog, sources and tests. It prepares an [MPO v1.3 packet](templates/PACKET_TEMPLATE.md) with scope, base commit, approval source and acceptance criteria.
2. The workspace records receipt and preflight at the verified revision. Approved scope plus a grounded packet and satisfactory preflight permit implementation. Material changes in scope or policy and unresolved risks go to Jake.
3. The workspace implements the change, runs tests and reviews the diff. The teammate or workspace records a post-build audit against the criteria and records open discrepancies.
4. Record the PR, authorized merge, operator retest and release as separate outcomes. Log the work in `WORK_LOG.md` and update affected project-state records.

See [the development lifecycle](DEV_LIFECYCLE.md) and [the orchestration policy](ORCHESTRATION.md) for protected surfaces, gates and packet details.

---

## How Work Gets Logged

Every completed sprint, packet, or significant change must be recorded in `WORK_LOG.md`. This is not optional. The work log is the project's institutional memory and the primary tool for preventing re-derivation of settled decisions.

Required fields per entry: date, packet ID (if applicable), scope summary, changed files, test evidence, commit/PR reference, and any decisions made. See `templates/WORK_LOG_ENTRY_TEMPLATE.md` for the format.

---

## Documents Retired by This Consolidation

The following documents from the prior documentation set have been absorbed into the current set and should not be recreated:

| Retired Document | Absorbed Into |
|-----------------|---------------|
| `RECOVERY_READ_FIRST.md` | `INDEX.md` (this file) |
| `RECOVERY_PROGRAM.md` | `WORK_LOG.md` (recovery phases are historical record) |
| `RECOVERY_LEDGER.md` | `WORK_LOG.md` (completion evidence preserved) |
| `PROCESS_PIPELINE.md` | `ROADMAP.md` (pipeline phase, deferred tracks, anti-debt rules) |
| `CLAUDE_CODE_SPRINT_DIRECTIVE.md` | `DEV_LIFECYCLE.md` + `ORCHESTRATION.md` (rules are in governance docs) |
| `CODEBASE_STACK_LOG.md` | `ARCHITECTURE.md` (runtime flow section) |
| `ARCHITECTURE_PLAN.md` | `WORK_LOG.md` (TDC-1 completion record) |
| `ARCHITECTURE_PROGRESS_LOG.md` | `WORK_LOG.md` (TDC-1 progress record) |
| `TEST_MATRIX.md` | `KNOWN_ISSUES.md` (gate summary) |
| `MIGRATION_NOTES.md` | `WORK_LOG.md` (version migration records) |
| `MPO_META_COGNITION_ARCH_EXTENSION.md` | `ROADMAP.md` (deferred track) |
| `MPO_META_COGNITION_PROGRESS.md` | `WORK_LOG.md` (progress record) |
| `STREAMING_HEADLESS_ARCH_PLAN.md` | `ROADMAP.md` (completed/deferred) |
| `STREAMING_HEADLESS_PROGRESS.md` | `WORK_LOG.md` (completion record) |
| All `SPRINT_*.md` files | `WORK_LOG.md` (sprint completion records) |
| All `ORCH-*.md` packets | `archive/packets/` (historical reference only) |

**Rule:** Do not create new top-level documentation files without operator approval. New work is logged in `WORK_LOG.md`, not in new standalone documents.
