# Bridge Auto Continuity Follow-Up

Updated: 2026-04-10
Related packet: ORCH-20260409-001
Status: draft follow-up

## Summary

Post-merge runtime testing shows:
- manual-send continuity is fixed
- Bridge Auto still has an unseeded first-turn path

Observed sequence:
- 3 manual turns
- then 1 Bridge Auto run of 3
- first OpenAI auto turn did not see prior committed chat history

## Root Cause Shape

The manual-send path in `ui/app.py::_start_session_send()` now seeds committed typed turns into both:
- `ProviderTurnAdapter(...)`
- `WorkerSession(...)`

The Bridge Auto path in `ui/app.py::bridge_auto()` still constructs:
- `ProviderTurnAdapter(...)` inside `_make_executor(...)`
- autonomous `WorkerSession(...)`

without passing `seed_turns`.

## Required Narrow Fix

1. Build:
   - `seed_turns = self._transcript_mgr.get_committed_typed_turns()`
2. Pass `seed_turns` into:
   - each `ProviderTurnAdapter(...)` created by `_make_executor(...)`
   - the autonomous `WorkerSession(...)`
3. Add regression proof:
   - after N committed manual turns, the first Bridge Auto provider turn sees seeded history
   - seeded history is not durably re-committed as new turns

## Scope Lock

In scope:
- `ui/app.py`
- directly related autonomous-path helper surface if strictly required
- focused regression test(s)

Out of scope:
- schema changes
- persistence redesign
- transcript render changes
- architecture simplification
- reopening the manual-send packet unless new evidence forces it

## Acceptance Criteria

- First Bridge Auto provider turn sees prior committed session history
- No duplicate durable commit of seeded history occurs
- No schema/persistence/render changes are introduced
- Follow-up remains a narrow continuity patch
