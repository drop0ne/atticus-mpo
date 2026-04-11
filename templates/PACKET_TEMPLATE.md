# ORCH-YYYYMMDD-###

Status: DRAFT
Packet Class: bugfix | feature | refactor | test | docs | infra
Repo: drop0ne/atticus-mpo
Base Branch: release/stable
Target Branch: <class>/<date>-<slug>

---

## Orchestration Metadata

```
MPO_SPEC_VERSION: 1.1
PACKET_ID: ORCH-YYYYMMDD-###
REPO: drop0ne/atticus-mpo
BASE_BRANCH: release/stable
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

<What is broken, missing, or suboptimal. Evidence only — no speculation.>

---

## Proposed Fix

<What the fix is and how it works. Be specific about files and logic.>

---

## In Scope

- ...

## Out of Scope

- ...

---

## Files Expected to Change

- `path/to/file1.py`
- `path/to/file2.py`

---

## Acceptance Criteria

- [ ] ...
- [ ] ...

---

## Test Plan

```
pytest tests/test_relevant.py -v
ruff check .
mypy .
```

---

## Stop Conditions

- Do not widen scope
- Do not rename unrelated files
- Do not edit docs unless listed in scope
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

## Review Notes

<Append review notes using `templates/REVIEW_APPEND_TEMPLATE.md` format.>

---

## Post-Sprint Logging

After this packet is COMPLETE, append a work log entry to `WORK_LOG.md` using `templates/WORK_LOG_ENTRY_TEMPLATE.md`. Update `ROADMAP.md` and `KNOWN_ISSUES.md` to reflect the new baseline.
