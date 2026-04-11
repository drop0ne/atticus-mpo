# Review Append Template

Each reviewer appends exactly one note per review round in this format:

---

```
REVIEW_APPEND
- reviewer: <model or human name>
- review_round: <n>
- verdict: pass | pass_with_changes | blocked
- confidence: high | medium | low
- scope_check: pass | fail
- safety_check: pass | fail
- factuality_check: pass | fail
- clarity_check: pass | fail
- issues_found:
  1. ...
- required_edits_before_build:
  1. ...
- optional_improvements:
  1. ...
- handoff_decision: relay_to_next_reviewer | relay_to_operator | blocked
```

---

## Rules

- One note per reviewer per round. Do not overwrite previous rounds.
- If the verdict is `blocked`, the packet cannot proceed to build.
- Required edits must be resolved before the packet can advance to `APPROVED_FOR_BUILD`.
- Optional improvements are logged but do not block progress.
- The handoff decision determines who receives the packet next.
