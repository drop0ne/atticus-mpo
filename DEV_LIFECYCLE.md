# ATTICUS Development Lifecycle

**This file is a directive for AI models and human contributors operating on this codebase.**

If you are an AI model (Claude, ChatGPT, Gemini, or any other) reading this as part of a build, audit, or review task, follow the process described below. If you are a human contributor, the same rules apply.

---

## Multi-Model Orchestration Roles

ATTICUS is developed using a four-layer, single-writer orchestration pipeline. Full governance details are in `ORCHESTRATION.md`. The role table and default bindings are in `INDEX.md`.

| Role | ID | Function | Constraint |
|------|----|----------|------------|
| **Packet Controller** | `ATTICUS-CTRL-NODE` | Drafts scope, normalizes packets, tracks backlog and handoff state | No repo writes |
| **Strategist / Verifier** | `ATTICUS-STRAT-NODE` | Challenges assumptions, hardens scope, performs alternate-path review | No repo writes |
| **Implementation Reviewer** | `ATTICUS-IMPL-NODE` | Performs deep technical review, architecture critique, and failure-mode analysis | No repo writes |
| **Builder / Writer** | `ATTICUS-BUILD-NODE` | Executes approved packets, edits repo, runs tests, prepares commit/PR output | No scope expansion; sole writer |

**You must identify which role you are assigned before proceeding.** Your role is specified in the builder prompt you received. If no role is specified, ask the operator.

---

## Sprint Execution Standard

Every sprint follows this scaffold:

```
[Signal Intake]    — Acknowledge inputs, identify role, verify baseline
[Plan & DoD]       — State plan, scope, definition of done
[Execution]        — Build, modify, or review
[Verification]     — Test results, acceptance criteria check
[Final]            — Artifact names, SHA-256, gate summary
[Backlog / Next]   — What comes after this sprint
```

**Do not skip stages.** If a stage is inapplicable, state why.

---

## Engineering Rules

1. **Do not silently expand scope.** If the sprint prompt says "do X," do X and only X.
2. **Do not introduce feature work outside the locked sprint.**
3. **Preserve runtime behavior** unless correctness, safety, or explicit sprint scope requires change.
4. **State uncertainty explicitly.** If a claim is not independently verified, label it "under active verification."
5. **Prefer additive changes over rewrites** unless removal is explicitly required.
6. **Maintain traceability** from prompt → files → tests → gate results.
7. **Do not claim live-provider verification** unless you actually ran it with real API keys.
8. **Log all completed work.** After a sprint closes, append the completion record to `WORK_LOG.md` using `templates/WORK_LOG_ENTRY_TEMPLATE.md`. This is not optional.
9. **Update project state docs.** After a sprint closes, update `ROADMAP.md` and `KNOWN_ISSUES.md` to reflect the new baseline. Do not leave stale status records.
10. **Do not create new top-level documents.** New work is logged in `WORK_LOG.md`. New governance rules are added to existing governance docs. New doc files require operator approval.

---

## Gate Requirements

Every sprint must pass these gates before delivery:

| Gate | Tool | Standard |
|------|------|----------|
| Tests | `pytest` | All pass (skips allowed for headless CI) |
| Lint | `ruff check .` | 0 errors |
| Types | `mypy .` | 0 errors (pre-existing errors are documented in `KNOWN_ISSUES.md`) |

---

## Deliverable Standard

Every sprint produces:

1. **Changed files list** — Exact paths, line counts, and summary of changes.
2. **Test evidence** — Gate results (pytest, ruff, mypy) with counts.
3. **Commit/PR reference** — SHA and PR number.
4. **Work log entry** — Appended to `WORK_LOG.md`.
5. **Updated state docs** — `ROADMAP.md` and `KNOWN_ISSUES.md` reflect the new baseline.

Optional (when applicable):
- **Artifact ZIP** — `atticus_v{version}.zip` with SHA-256
- **SESSION_OFFLOAD** — Full change manifest and restoration instructions (for complex sprints)

---

## Protected Surfaces

These must not be modified without explicit sprint scope:

- `core/trace_context.py` — thread-local correlation context
- `services/audit_service.py` — durable audit trail
- `persistence/migrations.py` — schema migration chain
- `persistence/sqlite_store.py` — core persistence layer
- Schema version (currently v9) — no silent migrations
- WorkerSession headless execution model
- Multi-agent loop architecture (signal parser, coordinator, distillation)
- beta.1.1 downstream protections (corruption hardening, finish_reason, incomplete-turn handling)
- Sampling safety envelope (resolver exclusivity)

---

## How to Add New Work

1. Consult `ROADMAP.md` for the current backlog and priorities.
2. New work must be proposed as a sprint with locked scope.
3. The sprint goes through the orchestration pipeline (see `ORCHESTRATION.md`):
   - **Controller** drafts the packet
   - **Strategist** challenges and hardens scope
   - **Reviewer** validates architecture and failure modes
   - **Operator** approves or rejects
   - **Builder** executes after operator approval
   - **Auditor** post-build audits before marking COMPLETE
4. Each sprint produces the standard deliverable set (see above).
5. After delivery, the work is logged in `WORK_LOG.md` and state docs are updated.

---

## How to Log Completed Work

After every sprint, packet, or significant change:

1. Open `WORK_LOG.md`.
2. Add a new entry at the top of the log (reverse chronological order).
3. Use the format in `templates/WORK_LOG_ENTRY_TEMPLATE.md`.
4. Include: date, packet ID, scope, changed files, test evidence, commit/PR, decisions made.
5. Update `ROADMAP.md` status table and `KNOWN_ISSUES.md` as needed.

This ensures that any future worker — human or AI — can reconstruct the project state without chat logs or tribal knowledge.

---

## Epistemic Discipline

- **Canonical > Operator > Session > Inferred** (authority order for claims)
- Narrative does not override canon. Inference is not memory.
- If a baseline claim is not independently supported by the artifact, do not restate it as stronger than the evidence supports.
- "Under active verification" means the claim is plausible but not independently proven in the current build environment.

---

## Files to Read First

When onboarding to this codebase, follow the reading order in `INDEX.md`.
