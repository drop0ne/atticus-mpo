# MPO development packet template

Copy this illustrative draft, assign the real ORCH ID and replace the sample scope, role identities and pinned base with the actual assignment. The SHA below identifies a historical repository revision. The draft records no approval, execution or audit.

[Signal Intake]

Example request for a documentation-only correction. Cite the operator’s actual request and relevant code, test or document when preparing a live packet.

[Plan & DoD]

Resolve the default branch and base SHA, compare the install guidance with the entry point, and check the updated links. Record the proposed change, expected failure modes and how to reverse it.

[Execution]

ORCHESTRATION_METADATA

- MPO_SPEC_VERSION: 1.3
- PACKET_ID: ORCH-20000101-001
- REPO: drop0ne/atticus-mpo
- BASE_BRANCH: release-candidate
- BASE_COMMIT: 1fa1501071bb892b0685d5d024d277ddb8988eed
- TARGET_BRANCH: docs/example-launch-guidance
- TASK_CLASS: docs
- OPERATOR: Jake
- CONSENSUS_STATUS: DRAFT
- WRITER_OF_RECORD: Designated ChatGPT coding workspace (example)
- TEAMMATE_OF_RECORD: ChatGPT engineering teammate chat (example)
- OPERATOR_APPROVAL_SOURCE: Pending. Example packet only.

LAST_REVIEW_NOTE

- reviewer: ChatGPT engineering teammate (example assignment)
- assessment: Pending source review.

CONSENSUS_LEDGER

- ChatGPT: Draft prepared as an example. Teammate review pending.
- Workspace: Receipt and pinned-base preflight pending.
- Operator: Scope approval pending.

BUILDER_PACKET

- objective: Clarify which desktop entry point a contributor should use.
- files_expected_to_change: README.md
- acceptance_criteria: The launch guide identifies the correct entry point and its referenced path resolves at the reviewed revision.
- in_scope: The launch paragraph and its repository link.
- out_of_scope: Runtime, packaging, provider behavior and release.
- verification_evidence: Pending. Record command or inspection, revision and actual result.
- acceptance_evidence: Pending. Map each criterion to observed evidence.
- post_build_audit: Pending. Record reviewer identity, reviewed commit or diff, findings and disposition.

[Verification]

Record the commands actually run, environment, counts and skipped or blocked checks. Keep evidence of a workspace check separate from an operator retest.

[Final]

Implementation, PR, merge, operator retest and release are pending in this example. Record each applicable outcome and its evidence separately.

[Backlog / Next]

The teammate supplies the live request and source-grounded packet. On receipt, the workspace checks the current base, relevant open changes, scope and authorization.
