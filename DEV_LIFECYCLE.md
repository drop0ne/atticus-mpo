# ATTICUS Development Lifecycle

Every AI model or human contributor preparing, building or auditing a change follows this lifecycle.

---

## Development roles

Jake sets scope, priorities and release decisions. The ChatGPT engineering teammate is the repository’s non-writing controller. It prepares work packets from operator reports, source files and tests. The designated ChatGPT coding workspace is the sole writer and carries an authorized packet through implementation, testing, technical review and reporting. Both surfaces maintain the authorized project records. See [ORCHESTRATION.md](ORCHESTRATION.md) for the handoff and approval rules.

Historical multi-model packets use `ATTICUS-IMPL-NODE` for the April implementation reviewer. Preserve that attribution when tracing an older change.

Identify the packet, the role and the actual surface in each handoff. The workspace acts on routine decisions within scope and escalates material changes or unresolved risks to Jake.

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
3. **Commit/PR reference** — Base and head SHAs, PR number and state, and the authorized target commit if merged.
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

1. Consult `ROADMAP.md` and the current operator instruction. Use a stable packet ID for the assignment.
2. The teammate prepares the [current packet](templates/PACKET_TEMPLATE.md) with relevant sources, a pinned base, scope, acceptance criteria and approval provenance. Record delivery of the packet and its revision.
3. The workspace records receipt, resolves the current base, checks the tree and overlapping changes, and verifies authorization for the locked scope. Record a changed baseline and its impact.
4. The workspace executes the authorized work, runs the applicable regression gates, and reviews the complete diff. Record what ran, what failed and what remains unverified.
5. The teammate or workspace audits the implementation and evidence against the packet’s criteria. Identify the reviewing surface and revision. Track PR, authorized merge, operator retest and release as separate events.
6. Record the outcome in `WORK_LOG.md` and update the affected state documents and project records.

---

## How to Log Completed Work

After every sprint, packet, or significant change:

1. Open `WORK_LOG.md`.
2. Add a new entry at the top of the log (reverse chronological order).
3. Use the format in `templates/WORK_LOG_ENTRY_TEMPLATE.md`.
4. Include date, packet ID, scope and approval source, changed files, test evidence, acceptance review, commit/PR state and material decisions. Identify the authoring and reviewing surfaces. Record operator retest and release when evidenced.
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
