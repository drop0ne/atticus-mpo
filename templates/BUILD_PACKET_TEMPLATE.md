# Coding workspace handoff

The engineering teammate sends this brief with the exact [v1.3 packet](PACKET_TEMPLATE.md) text or its authorized location and revision. The complete packet carries the validator fields. The workspace owns implementation, verification and technical review under the cited authorization.

| Handoff item | Record |
| --- | --- |
| Work instruction | Stable packet ID, revision, objective, designated teammate and coding workspace |
| Scope authorization | Operator, source and date of the instruction, approved scope and limits |
| Source baseline | Repository, base branch, full base SHA, target branch, pertinent files and prior evidence |
| Work and acceptance | Required changes, expected files, failure/rollback considerations, measurable acceptance criteria and test plan |
| Prepared and delivered | Actual teammate, date, packet revision and handoff reference |

## Workspace receipt and execution

Record receipt against the same packet ID. Verify the remote base, working tree, outstanding changes, permissions and protected surfaces. Record any re-pin and its effect on scope. Make routine implementation choices within the authorized scope. Bring a material expansion, policy decision or unresolved risk back to Jake.

After execution, return the following evidence to the packet and [work log](WORK_LOG_ENTRY_TEMPLATE.md):

1. Changed paths, relevant diff and commit.
2. Test commands, environment, results, skips, failures and remaining limitations.
3. Acceptance outcomes and the post-build auditor’s identity, reviewed revision and findings.
4. PR and merge state. Record authorization and the actual target commit if merged.
5. Operator retest, release decision and follow-up, each with its own evidence or pending status.
