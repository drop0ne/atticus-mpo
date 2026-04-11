# Claude Code Build Packet

**This is the stripped execution packet for ATTICUS-BUILD-NODE. Claude Code should receive this, not the full chat history.**

---

## Repo

- **repo:** drop0ne/atticus-mpo
- **base_branch:** release/stable
- **target_branch:** <class/date-slug>

## Authority

- **writer_of_record:** Claude Code
- **approved_by:** Jake
- **consensus_status:** APPROVED_FOR_BUILD

## Objective

<Single concrete objective.>

## In Scope

- ...

## Out of Scope

- ...

## Files Expected to Change

- `path/to/file1.py`
- `path/to/file2.py`

## Required Actions

1. ...
2. ...

## Test Plan

```
pytest tests/test_relevant.py -v
ruff check .
mypy .
```

## Acceptance Criteria

- ...

## Stop Conditions

- Do not widen scope
- Do not rename unrelated files
- Do not edit docs unless listed
- Stop and report if hidden dependency blocks progress

## Output Format

After execution, report:

1. **Summary** — what was done
2. **Changed files** — exact paths and line counts
3. **Tests run** — gate results (pytest, ruff, mypy)
4. **Failures** — any failures and their cause
5. **Diff notes** — anything notable in the diff
6. **Commit message proposal**
7. **PR summary draft**

## Post-Build

After the build is audited and marked COMPLETE:

1. Append a work log entry to `WORK_LOG.md` using `templates/WORK_LOG_ENTRY_TEMPLATE.md`
2. Update `ROADMAP.md` status if applicable
3. Update `KNOWN_ISSUES.md` if issues were resolved or discovered
