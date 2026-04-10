# Claude Code Sprint Directive

Use the repo plan as the source of truth.

Read in order:
1. `RECOVERY_READ_FIRST.md`
2. `RECOVERY_PROGRAM.md`
3. `RECOVERY_LEDGER.md`
4. `packets/`

Execute phases in repo order, with the Bridge Auto continuity follow-up first if it is still open.

Current execution order:
- `ORCH-20260410-008` if still open
- `ORCH-20260409-002`
- `ORCH-20260409-003`
- `ORCH-20260409-004`
- `ORCH-20260409-005`
- `ORCH-20260409-006`
- `ORCH-20260409-007`
- final integrated test gate

For each phase:
- verify current repo reality before changing code
- implement only the packet scope
- run `pytest`
- run `ruff check .`
- run `mypy .`
- verify the packet acceptance criteria against the actual diff and test output
- record evidence before claiming completion
- continue to the next phase unless a real stop condition is hit

Stop only if:
- current repo reality invalidates the packet
- required changes cross protected surfaces beyond scope
- tests cannot support the completion claim
- a broader refactor is required than the packet allows
- operator decision is required

Do not stop at a local success if the next packet is ready.
Do not claim sprint completion without the final integrated test gate.
