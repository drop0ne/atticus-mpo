# Review note

Append a dated note against the packet ID and revision for each review round. Identify the actual role and review stage so that a teammate’s source review, the workspace’s preflight and a post-build audit can be traced separately.

```text
REVIEW_APPEND
- packet_id_and_revision: <ID and revision or full commit>
- reviewer: <ChatGPT teammate or designated ChatGPT coding workspace>
- stage: <packet review, workspace preflight or post-build audit>
- review_round_and_date: <round and date>
- assessment: <pass, pass_with_changes or blocked>
- confidence: <high, medium or low, with the reason where material>
- scope_safety_factuality_clarity: <findings from each applicable check>
- scope_and_authorization: <operator source, boundaries and unresolved decisions>
- evidence: <sources, diff, commands and observed results>
- findings_and_required_changes: <specific findings, failures or none observed>
- remaining_uncertainty: <limits or pending checks>
- handoff_decision: <return for correction, ready for workspace, ready for operator decision or audit complete>
```

Preserve previous rounds. Close required findings with evidence from the corrected revision. Record the operator’s retest or release decision separately from the reviewer’s assessment.
