# ATTICUS Development Lifecycle Plan

**This file is a directive for AI models operating on this codebase.**

If you are an AI model (Claude, ChatGPT, Gemini, or any other) reading this package as part of a build, audit, or review task, follow the process described below.

---

## Multi-Model Orchestration Roles

ATTICUS is developed using a four-layer, single-writer orchestration pipeline. Full governance details are in `ORCHESTRATION.md`.

| Role | ID | Function | Constraint |
|------|----|----------|------------|
| **Packet Controller** | `ATTICUS-CTRL-NODE` | Drafts scope, normalizes packets, tracks backlog and handoff state | No repo writes |
| **Strategist / Verifier** | `ATTICUS-STRAT-NODE` | Challenges assumptions, hardens scope, performs alternate-path review | No repo writes |
| **Implementation Reviewer** | `ATTICUS-IMPL-NODE` | Performs deep technical review, architecture critique, and failure-mode analysis | No repo writes |
| **Builder / Writer** | `ATTICUS-BUILD-NODE` | Executes approved packets, edits repo, runs tests, prepares commit/PR output | No scope expansion; sole writer |

**Canonical Binding & Surfaces (Current Baseline):**

Writer binding is packet-specific but defaults to the following strict boundaries:
- `ATTICUS-CTRL-NODE` = ChatGPT
- `ATTICUS-STRAT-NODE` = Gemini (Browser)
- `ATTICUS-IMPL-NODE` = Claude Desktop App (primary) / Cowork (alternate)
- `ATTICUS-BUILD-NODE` = Claude Code (sole writer)
- **IDE Surface** = Visual Studio 2026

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

---

## Gate Requirements

Every sprint must pass these gates before delivery:

| Gate | Tool | Standard |
|------|------|----------|
| Tests | `pytest` | All pass (skips allowed for headless CI) |
| Lint | `ruff check .` | 0 errors |
| Types | `mypy .` | 0 errors |

---

## Deliverable Standard

Every sprint produces:

1. **Artifact ZIP** — `atticus_v{version}.zip` with SHA-256
2. **KNOWN_ISSUES** — Cumulative, separating verified vs. under-active-verification
3. **SESSION_OFFLOAD** — Full change manifest, protected surfaces, restoration instructions

---

## Protected Surfaces

These must not be modified without explicit sprint scope:

- `core/trace_context.py` — thread-local correlation context
- `services/audit_service.py` — durable audit trail
- `persistence/migrations.py` — schema migration chain
- `persistence/sqlite_store.py` — core persistence layer
- Schema version (currently v8) — no silent migrations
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
   - **Builder** executes after operator approval
4. Each sprint produces the standard deliverable triad (artifact + KNOWN_ISSUES + SESSION_OFFLOAD).
5. After delivery, the artifact is audited before becoming the baseline for the next sprint.

---

## Epistemic Discipline

- **Canonical > Operator > Session > Inferred** (authority order for claims)
- Narrative does not override canon. Inference is not memory.
- If a baseline claim is not independently supported by the artifact, do not restate it as stronger than the evidence supports.
- "Under active verification" means the claim is plausible but not independently proven in the current build environment.

---

## Files to Read First

When onboarding to this codebase, read in this order:

1. `DEV_LIFECYCLE.md` (this file) — process and rules
2. `ORCHESTRATION.md` — multi-model governance, roles, packet schema
3. `ROADMAP.md` — what's planned and what's done
4. `KNOWN_ISSUES.md` — current state of the codebase
5. `ARCHITECTURE.md` — structural overview
6. `README.md` — project description and setup
7. `DECISIONS.md` — historical decision log
