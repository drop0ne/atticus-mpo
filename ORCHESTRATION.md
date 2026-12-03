# ATTICUS MPO development governance

MPO_SPEC_VERSION: 1.3

Jake’s standing decision of December 3, 2026 (ORCH-20261203-003 / MPO-DEV-209) assigns MPO development to ChatGPT. This policy governs repository work. The packet format has its own version. See [VERSIONING.md](VERSIONING.md) for the application and embedded ATTICUS framework versions and [README.md](README.md) for runtime provider support.

## Roles and authority

| Who | Responsibilities |
| --- | --- |
| Jake, operator | Sets objectives, scope, priorities and acceptance criteria. Decides material policy changes, authorizes merges and makes release decisions. Records observations from operator testing. |
| ChatGPT engineering teammate, packet controller | Analyzes sources and operator reports, prepares the packet, identifies affected interfaces and tests, and maintains handoff records. Has read-only access to the repository in this role. |
| Designated ChatGPT coding workspace, writer of record | Owns the authorized packet through implementation, test execution, technical review and reporting. It is the sole repository writer and may commit, open PRs and merge within the operator’s authorization. |

The teammate and workspace can review evidence produced in the other surface. Identify the actual reviewing surface and the evidence it inspected. A review by two ChatGPT surfaces is a same-platform review. Record a workspace self-audit as such.

## From request to delivery

1. **Scope and packet.** The teammate records the operator’s requested outcome, approval source, stable packet ID, scope limits, failure and rollback considerations, and measurable acceptance criteria. Identify relevant code, tests and earlier records. Deliver the exact packet text or its authorized location and revision to the workspace. Keep private reports, raw chat evidence and credentials in their authorized records.
2. **Workspace receipt and preflight.** Record the packet ID and revision received. Resolve the current remote default branch (normally `release-candidate`) and full base commit. Compare it with the packet, inspect the working tree, outstanding changes and relevant protected surfaces. If the base advanced, record the new SHA and overlap assessment before editing. Resolve existing authorization once. Routine choices inside the locked scope belong to the workspace.
3. **Build.** The workspace may begin once the operator has authorized the scope, the packet is grounded in sources and preflight supports the change. Work on a task branch against the verified base. A material change in scope or policy, an unresolved material risk, or a required permission outside the authorization goes back to Jake.
4. **Verify and audit.** Record actual commands, environment, results, skips, failures and limits. The workspace reviews its diff. The teammate or workspace audits the resulting changes and evidence against the locked scope and each acceptance criterion. Identify reviewer and revision, record open findings and repeat affected checks after corrections. Use [the development lifecycle](DEV_LIFECYCLE.md) for regression gates and protected surfaces.
5. **Deliver and close.** Record the branch, commit, PR and its state. Verify an authorized merge on the target branch. Record operator retest and release decisions separately, with dates and evidence as applicable. Log partial outcomes and remaining work under the same ID. Use [the work log](WORK_LOG.md) and maintain the corresponding project records.

| Packet status | Meaning |
| --- | --- |
| `DRAFT` / `UNDER_REVIEW` | The teammate is preparing the packet or reviewing its scope and evidence. |
| `READY_FOR_OPERATOR` | The packet needs a scope or policy decision from Jake. |
| `APPROVED_FOR_BUILD` | The approval source covers the proposed work. The workspace records receipt and preflight before editing. |
| `BUILT_PENDING_AUDIT` | The workspace has a specific implementation and verification record to audit. |
| `COMPLETE` | The packet’s acceptance and audit outcomes support closure. Record PR, merge, retest and release separately. Any criterion requiring an outstanding retest remains pending. |

## Branch and workspace

Use a task branch named for the change, such as `bugfix/<date>-<slug>`, `feature/<date>-<slug>`, `refactor/<date>-<slug>`, `test/<date>-<slug>`, `docs/<date>-<slug>` or `orchestration/<date>-<slug>`. The workspace records the branch and exact base in the packet. Visual Studio 2026 can host local inspection and testing. Repository authority comes from the operator’s assignment to the coding workspace.

## Packet format 1.3

Copy [the current packet template](templates/PACKET_TEMPLATE.md). Replace the example identities, baseline, scope and evidence with the actual assignment. Keep the six bracketed headings in order and the four literal block names inside `[Execution]`. Put each field on one line as `- field: value`. Use a concrete pending status where a review or result has yet to occur.

| Block | Required fields |
| --- | --- |
| `ORCHESTRATION_METADATA` | `MPO_SPEC_VERSION`, `PACKET_ID`, `REPO`, `BASE_BRANCH`, `BASE_COMMIT` (40 hex digits), `TARGET_BRANCH`, `TASK_CLASS`, `OPERATOR`, `CONSENSUS_STATUS`, `WRITER_OF_RECORD`, `TEAMMATE_OF_RECORD`, `OPERATOR_APPROVAL_SOURCE` |
| `LAST_REVIEW_NOTE` | `reviewer`, `assessment` |
| `CONSENSUS_LEDGER` | `ChatGPT` for teammate review, `Workspace` for receipt and preflight, `Operator` for the scope decision |
| `BUILDER_PACKET` | `objective`, `files_expected_to_change`, `acceptance_criteria`, `in_scope`, `out_of_scope`, `verification_evidence`, `acceptance_evidence`, `post_build_audit` |

Use [the builder brief](templates/BUILD_PACKET_TEMPLATE.md) to relay an approved packet without reconstructing its original chat. [Review notes](templates/REVIEW_APPEND_TEMPLATE.md) retain findings and handoff decisions across revisions. The [work log entry](templates/WORK_LOG_ENTRY_TEMPLATE.md) records delivery. A successful structural check confirms that the packet can be read. The operator’s actual instruction supplies authority.

To check a full packet from the repository root, replace the template path with the path of the packet under review:

```sh
python -c "from pathlib import Path; from core.packet_validator import validate_packet; r=validate_packet(Path('templates/PACKET_TEMPLATE.md').read_text(encoding='utf-8')); print(r.summary()); raise SystemExit(int(not r.valid))"
```

## Historical packets

MPO 1.1 and the [April v1.2 template](templates/PACKET_TEMPLATE_v1_2.md) recorded earlier assignments to ChatGPT, Gemini, Claude Desktop/Cowork and Claude Code. The [policy at the preceding baseline](https://github.com/drop0ne/atticus-mpo/blob/1fa1501071bb892b0685d5d024d277ddb8988eed/ORCHESTRATION.md), [archived packets](archive/packets/) and Git history preserve those attributions. The validator supports legacy required fields and the historical `CLAUDE_CODE_BUILD_PACKET` alias for those formats.

When an open legacy packet resumes under the December decision, identify superseded external review slots as `NOT_REQUIRED` and cite the standing directive in the handoff. Preserve any real votes already recorded. Use current approval, receipt and audit evidence for the remaining work.
