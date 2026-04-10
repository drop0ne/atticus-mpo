# ATTICUS Recovery Orchestration — Quickstart

Updated: 2026-04-10
Scope: `drop0ne/atticus-mpo` staged 7-phase recovery workflow
Audience: operator, volunteers, reviewers, builder

---

## Purpose

This file is the launch sheet for the ATTICUS recovery prompt bundle.

Use it when you need to start recovery work quickly without reconstructing the orchestration pattern from chat history.

It tells you:

- which model gets which prompt
- what order to run the roles in
- what each role must verify against the real codebase
- how a phase moves from packet to build to audit

---

## Read First

Before using any role prompt, read these in order:

1. `RECOVERY_READ_FIRST.md`
2. `RECOVERY_PROGRAM.md`
3. `RECOVERY_LEDGER.md`
4. `prompts/recovery/UNIVERSAL_DROPIN_BUNDLE.md`

Then load the role-specific prompt for the model you are about to use.

---

## Role Map

| Model | Role | Prompt File | Repo Writes |
|------|------|-------------|-------------|
| ChatGPT | `ATTICUS-CTRL-NODE` | `prompts/recovery/CHATGPT_CTRL_DROPIN.md` | No |
| Gemini | `ATTICUS-STRAT-NODE` | `prompts/recovery/GEMINI_STRAT_DROPIN.md` | No |
| Claude Opus | `ATTICUS-IMPL-NODE` | `prompts/recovery/CLAUDE_OPUS_IMPL_DROPIN.md` | No |
| Claude Code | `ATTICUS-BUILD-NODE` | `prompts/recovery/CLAUDE_CODE_BUILD_DROPIN.md` | Yes |

Claude Code is the only writer.

---

## Standard Launch Order

For each recovery phase, run the roles in this order:

1. **ChatGPT** — packet controller
2. **Gemini** — strategist / alternate-path challenger
3. **Claude Opus** — implementation reviewer / failure-mode auditor
4. **Operator** — approval or revision
5. **Claude Code** — sole writer / builder
6. **ChatGPT or Gemini** — post-build audit

Do not skip directly from packet draft to build.

---

## What Each Role Must Check Against Reality

### 1. ChatGPT (`ATTICUS-CTRL-NODE`)
Must verify:
- current base branch
- packet still matches actual repo state
- named in-scope files still match the real code path
- acceptance criteria and stop conditions are precise enough to prevent false completion

Primary question:
- Does the packet still fit the repository that exists right now?

### 2. Gemini (`ATTICUS-STRAT-NODE`)
Must verify:
- hidden assumptions in the current packet
- whether the phase ordering still makes causal sense
- whether a narrower or safer alternative is needed

Primary question:
- Is this still the right phase, in the right order, for the actual codebase?

### 3. Claude Opus (`ATTICUS-IMPL-NODE`)
Must verify:
- actual active code path
- ownership boundaries and lifecycle boundaries
- likely side effects and false-pass risks
- minimum technically-sound change

Primary question:
- Will this packet survive contact with the real implementation?

### 4. Claude Code (`ATTICUS-BUILD-NODE`)
Must verify before writing:
- approved packet scope
- actual code still matches the packet's causal story
- no hidden dependency invalidates safe execution

Primary question:
- Can I implement the approved packet exactly, without widening scope?

---

## Standard Phase Flow

Use this sequence for every phase:

### Step A — Select the phase artifact
Choose the correct packet from `packets/ORCH-20260409-00X.md`.

### Step B — Load prompts
Load:
- universal bundle
- role-specific prompt for the current model

### Step C — Compare packet vs repo reality
The active model must separate:
- packet truth
- repo truth
- mismatch / delta

### Step D — Produce structured output
Use:
- `[Signal Intake]`
- `[Plan & DoD]`
- `[Execution]`
- `[Verification]`
- `[Final]`
- `[Backlog / Next]`

### Step E — Handoff
Pass the packet forward only if the role's review says the phase still matches reality.

### Step F — Build
Claude Code executes only after operator approval.

### Step G — Audit
A non-Claude model performs post-build audit before the phase is treated as complete.

### Step H — Update ledger
Update `RECOVERY_LEDGER.md` with:
- status
- evidence
- packet id
- branch
- PR
- commit SHA
- audit note

---

## Phase Lookup Table

| Phase | Packet | Core Question |
|------|--------|---------------|
| 1 | `ORCH-20260409-001` | Does the provider actually receive loaded session history on first manual send? |
| 2 | `ORCH-20260409-002` | Are mission-level results being treated like turn-level results anywhere real? |
| 3 | `ORCH-20260409-003` | Is the duplication symptom truly render-boundary only in the current code? |
| 4 | `ORCH-20260409-004` | Do all real completion paths restore correct final state? |
| 5 | `ORCH-20260409-005` | Do the tests directly protect the repaired seams? |
| 6 | `ORCH-20260409-006` | Which execution path is actually authoritative today? |
| 7 | `ORCH-20260409-007` | Do repo-visible governance rules really match how the team now works? |

---

## Minimal Operator Workflow

If you want the shortest correct workflow:

1. pick the phase packet
2. give ChatGPT the universal bundle + ChatGPT drop-in + packet
3. send resulting packet to Gemini with universal bundle + Gemini drop-in
4. send resulting packet to Claude Opus with universal bundle + Claude Opus drop-in
5. approve, revise, or block
6. send approved packet to Claude Code with universal bundle + Claude Code drop-in
7. run post-build audit
8. update ledger

---

## Anti-Drift Rule

At every stage, the active model must check whether the packet still matches the actual repo.

Do not let the process degrade into:
- repeating packet text
- trusting old chat memory
- assuming prior analysis is still current
- approving a phase because the wording is good

The repo is the source of truth.
The packet is a proposed action against that truth.

---

## Stop Conditions

Pause the phase and escalate if any of these become true:

- the packet no longer matches the current code path
- the required scope is broader than the phase allows
- the current base branch is no longer the correct baseline
- the fix would touch protected surfaces outside scope
- the tests cannot actually support the completion claim

---

## Success Condition

This quickstart is working if a volunteer can enter the repo cold and still answer:

- which phase is active
- which model does what
- what prompt to load
- what must be checked against the real code
- when the writer is allowed to build
- how completion becomes baseline truth
