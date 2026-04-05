"""
core/packet_validator.py
────────────────────────
Minimal raw-text validator for MPO v1.1 orchestration handoff packets.

Sprint: MPO-HARDEN-001
Packet: ORCH-20260405-001

Validates that a raw markdown packet string contains the required
scaffold sections, orchestration metadata blocks, and critical fields
defined by the Multi-Model Orchestration Policy v1.1.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """Single validation finding."""

    severity: Severity
    section: str
    message: str


@dataclass(frozen=True, slots=True)
class PacketValidationResult:
    """Aggregated result of validating a handoff packet."""

    valid: bool
    issues: tuple[ValidationIssue, ...] = ()

    def summary(self) -> str:
        if self.valid and not self.issues:
            return "Packet is valid."
        lines: list[str] = []
        for issue in self.issues:
            lines.append(f"[{issue.severity.upper()}] {issue.section}: {issue.message}")
        status = "VALID (with warnings)" if self.valid else "INVALID"
        lines.insert(0, f"Packet validation: {status}")
        return "\n".join(lines)


# ── Required scaffold sections ──────────────────────────────────────

REQUIRED_SCAFFOLD_SECTIONS: tuple[str, ...] = (
    "[Signal Intake]",
    "[Plan & DoD]",
    "[Execution]",
    "[Verification]",
    "[Final]",
    "[Backlog / Next]",
)

# ── Required blocks inside [Execution] ──────────────────────────────

REQUIRED_EXECUTION_BLOCKS: tuple[str, ...] = (
    "ORCHESTRATION_METADATA",
    "LAST_REVIEW_NOTE",
    "CONSENSUS_LEDGER",
    "BUILDER_PACKET",
)

# ── Required fields per block ───────────────────────────────────────

ORCHESTRATION_METADATA_FIELDS: tuple[str, ...] = (
    "MPO_SPEC_VERSION",
    "PACKET_ID",
    "REPO",
    "BASE_BRANCH",
    "TARGET_BRANCH",
    "TASK_CLASS",
    "OPERATOR",
    "CONSENSUS_STATUS",
    "WRITER_OF_RECORD",
)

CONSENSUS_LEDGER_FIELDS: tuple[str, ...] = (
    "ChatGPT",
    "ClaudeReview",
    "Gemini",
    "Operator",
)

LAST_REVIEW_NOTE_FIELDS: tuple[str, ...] = (
    "reviewer",
    "assessment",
)

BUILDER_PACKET_FIELDS: tuple[str, ...] = (
    "objective",
    "files_expected_to_change",
    "acceptance_criteria",
)


def _find_scaffold_issues(text: str) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for section in REQUIRED_SCAFFOLD_SECTIONS:
        if section not in text:
            issues.append(ValidationIssue(
                severity=Severity.ERROR,
                section="scaffold",
                message=f"Missing required section: {section}",
            ))
    return issues


def _extract_block_text(text: str, block_name: str) -> str | None:
    pattern = re.compile(
        rf"^[ \t]*{re.escape(block_name)}\s*$",
        re.MULTILINE,
    )
    match = pattern.search(text)
    if match is None:
        return None
    start = match.end()
    # Block extends until the next all-caps block header or end of text.
    next_block = re.compile(r"^[ \t]*[A-Z][A-Z_]{2,}\s*$", re.MULTILINE)
    end_match = next_block.search(text, start)
    return text[start:end_match.start()] if end_match else text[start:]


def _check_block_fields(
    text: str,
    block_name: str,
    required_fields: tuple[str, ...],
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    block_text = _extract_block_text(text, block_name)
    if block_text is None:
        issues.append(ValidationIssue(
            severity=Severity.ERROR,
            section=block_name,
            message=f"Missing required block: {block_name}",
        ))
        return issues

    stripped = block_text.strip()
    if not stripped:
        issues.append(ValidationIssue(
            severity=Severity.ERROR,
            section=block_name,
            message=f"Block {block_name} is present but empty.",
        ))
        return issues

    for f in required_fields:
        pattern = re.compile(rf"[-•]\s*{re.escape(f)}\s*:", re.IGNORECASE)
        if not pattern.search(block_text):
            issues.append(ValidationIssue(
                severity=Severity.ERROR,
                section=block_name,
                message=f"Missing required field: {f}",
            ))
    return issues


def _find_execution_block_issues(text: str) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    # Verify the [Execution] section exists before checking blocks.
    if "[Execution]" not in text:
        return issues  # Already caught by scaffold check.

    for block_name in REQUIRED_EXECUTION_BLOCKS:
        if block_name == "ORCHESTRATION_METADATA":
            issues.extend(_check_block_fields(text, block_name, ORCHESTRATION_METADATA_FIELDS))
        elif block_name == "CONSENSUS_LEDGER":
            issues.extend(_check_block_fields(text, block_name, CONSENSUS_LEDGER_FIELDS))
        elif block_name == "LAST_REVIEW_NOTE":
            issues.extend(_check_block_fields(text, block_name, LAST_REVIEW_NOTE_FIELDS))
        elif block_name == "BUILDER_PACKET":
            # Accept either BUILDER_PACKET or CLAUDE_CODE_BUILD_PACKET.
            bp_text = _extract_block_text(text, "BUILDER_PACKET")
            cc_text = _extract_block_text(text, "CLAUDE_CODE_BUILD_PACKET")
            if bp_text is None and cc_text is None:
                issues.append(ValidationIssue(
                    severity=Severity.ERROR,
                    section="BUILDER_PACKET",
                    message="Missing required block: BUILDER_PACKET or CLAUDE_CODE_BUILD_PACKET",
                ))
            else:
                actual_name = "BUILDER_PACKET" if bp_text is not None else "CLAUDE_CODE_BUILD_PACKET"
                issues.extend(_check_block_fields(text, actual_name, BUILDER_PACKET_FIELDS))
    return issues


def validate_packet(text: str) -> PacketValidationResult:
    """Validate a raw MPO v1.1 handoff packet string.

    Parameters
    ----------
    text : str
        The full markdown text of the handoff packet.

    Returns
    -------
    PacketValidationResult
        Aggregated validation result with human-readable issue list.
    """
    if not text or not text.strip():
        return PacketValidationResult(
            valid=False,
            issues=(ValidationIssue(
                severity=Severity.ERROR,
                section="packet",
                message="Packet text is empty.",
            ),),
        )

    issues: list[ValidationIssue] = []
    issues.extend(_find_scaffold_issues(text))
    issues.extend(_find_execution_block_issues(text))

    has_errors = any(i.severity == Severity.ERROR for i in issues)
    return PacketValidationResult(
        valid=not has_errors,
        issues=tuple(issues),
    )
