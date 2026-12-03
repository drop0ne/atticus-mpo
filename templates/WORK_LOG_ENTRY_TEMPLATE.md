# Work Log Entry Template

Copy this block and fill it in. Add it at the **top** of `WORK_LOG.md` (reverse chronological order).

---

```markdown
### YYYY-MM-DD — <Title: brief scope description>
- **Packet ID:** ORCH-YYYYMMDD-### (if applicable)
- **Roles and authority:** <actual teammate, writing workspace, approved scope and source reference safe for this audience>
- **Branch and base:** <branch name and full base SHA>
- **PR:** #<number> — **Commit:** <short SHA>
- **Scope:** <2–4 sentence description of what was done and why.>
- **Changed Files:** <list of files with line counts: `path/to/file.py` (+N, -N)>
- **Gate Results:** pytest <N> passed / <N> skipped / <N> failures; ruff <status>; mypy <status>
- **Acceptance and audit:** <criterion, evidence, reviewing surface, reviewed revision and unresolved findings>
- **Delivery:** <PR state, authorized merge SHA, operator retest and release decision; mark pending where applicable>
- **Decisions Made:** <any engineering decisions made during this sprint — reference DECISIONS.md if a new Dxx entry was added>
- **Notes:** <anything notable: out-of-scope findings, risks identified, follow-up needed>
```

---

## Rules

1. **Every completed sprint must have an entry.** No exceptions. If the work was done, it gets logged.
2. **Evidence over narrative.** Include commit SHAs, PR numbers, test counts, file paths. Do not summarize away the details.
3. **Partial work gets logged too.** If a sprint was interrupted or abandoned, record what was done, what remains, and why it stopped.
4. **Update state docs alongside the log.** After adding the entry, update `ROADMAP.md` (move items, update status) and `KNOWN_ISSUES.md` (resolve or add items) as needed.
5. **Do not delete entries.** If a PR is superseded, add a note to the original entry rather than removing it.

---

## Minimum Required Fields

A work log entry is not complete without:
- Date
- Scope summary
- Changed files list
- Gate results (pytest, ruff, mypy)
- Commit or PR reference

Optional but recommended:
- Packet ID
- Branch name
- Decisions made
- Notes and follow-up items
