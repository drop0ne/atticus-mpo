# ORCH-YYYYMMDD-###

> Historical MPO v1.2 template from April 2026. For a new work packet, copy [the current template](PACKET_TEMPLATE.md). The original assignments and scaffold below are preserved for interpreting older records.

Status: DRAFT
Packet Class: bugfix | feature | refactor | test | docs | infra
Repo: drop0ne/atticus-mpo
Base Branch: release/stable
Target Branch: <class>/<date>-<slug>

---

## Orchestration Metadata

```text
MPO_SPEC_VERSION: 1.2
PACKET_ID: ORCH-YYYYMMDD-###
REPO: drop0ne/atticus-mpo
BASE_BRANCH: release/stable
BASELINE_VERSION: v5.0.0b6
DOC_PROTOCOL: INDEX.md → DEV_LIFECYCLE.md → ORCHESTRATION.md → ROADMAP.md → KNOWN_ISSUES.md → WORK_LOG.md
TARGET_BRANCH: <branch>
TASK_CLASS: bugfix | feature | refactor | test | docs | infra
OPERATOR: Jake

CTRL_ROLE_ID: ATTICUS-CTRL-NODE
CTRL_SURFACE: chatgpt
STRAT_ROLE_ID: ATTICUS-STRAT-NODE
STRAT_SURFACE: gemini-browser
IMPL_ROLE_ID: ATTICUS-IMPL-NODE
IMPL_SURFACE: claude-desktop-app | cowork
BUILD_ROLE_ID: ATTICUS-BUILD-NODE
BUILD_SURFACE: claude-code

WRITER_OF_RECORD: Claude Code
WRITER_IDENTITY: claude-code-local
IDE_SURFACE: visual-studio-2026
REPO_WRITE_ALLOWED: true (for ATTICUS-BUILD-NODE only)

CONSENSUS_STATUS: DRAFT
CONSENSUS_OVERRIDE: none
LAST_REVIEWER: <model_name>
NEXT_REVIEWER: <model_name>

SCOPE_LOCK:
  IN_SCOPE: ...
  OUT_OF_SCOPE: ...
```

---

## Objective

<Single concrete objective in 1–3 sentences.>

---

## Problem Statement

<What is broken, missing, stale, or structurally risky. Evidence only.>

---

## Proposed Fix

<What should change and how. Be explicit about files, logic, and doc surfaces.>

---

## In Scope

- ...

## Out of Scope

- ...

---

## Files Expected to Change

- `path/to/file1.py`
- `path/to/file2.md`

---

## Acceptance Criteria

- [ ] ...
- [ ] ...

---

## Test Plan

```text
pytest tests/test_relevant.py -v
ruff check .
mypy .
```

For docs-only packets, replace with a documentation consistency review plus any targeted gates relevant to changed linted surfaces.

---

## Stop Conditions

- Do not widen scope
- Do not change runtime behavior unless runtime change is explicitly in scope
- Do not rename unrelated files
- Stop and report if hidden dependency blocks progress

---

## Consensus Ledger

| Reviewer | Status | Notes |
|----------|--------|-------|
| ChatGPT | pending | |
| ClaudeReview | pending | |
| Gemini | pending | |
| Operator | pending | |

---

## Post-Sprint Logging

After this packet is COMPLETE:
- append a work-log entry to `WORK_LOG.md` using `templates/WORK_LOG_ENTRY_TEMPLATE.md`
- update `ROADMAP.md`
- update `KNOWN_ISSUES.md`
- update `DECISIONS.md` if the packet establishes a durable rule or architecture decision
