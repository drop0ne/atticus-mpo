# Claude Code Recovery Closeout Directive

Use the repo as the source of truth.

Read in order:
1. `RECOVERY_READ_FIRST.md`
2. `RECOVERY_PROGRAM.md`
3. `RECOVERY_LEDGER.md`
4. `packets/ORCH-20260410-009.md`

This directive supersedes any older instruction that still says to keep executing Phases 2–7 as if they are open.

## What remains to finish the work

Do not reopen completed recovery phases unless new verified evidence forces it.

Finish-work tasks are:
- normalize repo-visible instructions to the completed recovery state
- record final promotion facts
- record the final integrated test gate as a repo-visible closeout artifact
- transition operator guidance from active recovery mode to stabilized baseline mode

## Required closeout facts to record

At minimum, the closeout state must reflect:
- Phase 6 merged via PR #86
- Phase 7 merged via PR #87
- `release-candidate` promoted into `release/stable` via PR #88
- stable synced back into `release-candidate` via PR #89

## Required final test evidence to record

Record:
- full `pytest` suite result
- targeted recovery regression result
- `ruff check .` result
- `mypy .` result
- explicit distinction between pre-existing unrelated failures/errors and new regressions

## Execution rules

For each finish-work change:
- verify current repo reality before editing docs
- keep scope docs-only unless a new verified regression forces code work
- preserve evidence accuracy
- do not overwrite history with vague narrative
- do not claim the project is finished unless the closeout evidence is recorded clearly

## Stop conditions

Stop only if:
- current repo reality contradicts the closeout assumptions
- a new verified regression reopens a recovery packet
- operator decision is required for promotion wording or final state classification

## Completion rule

The work is finished only when:
- the repo-visible instructions reflect that the recovery sprint has landed
- the final integrated test gate is recorded as evidence
- the promotion path through PRs #86–#89 is recorded clearly
- volunteers no longer need chat memory to know what remains
