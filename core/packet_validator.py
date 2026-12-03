"""Structural validation of raw MPO v1.1, v1.2 and v1.3 handoff packets.

The result describes the document's format. Approval, identity and evidence
are operator records and cannot be authenticated by this parser.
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


_CURRENT_METADATA_FIELDS = (
    *ORCHESTRATION_METADATA_FIELDS, "BASE_COMMIT", "TEAMMATE_OF_RECORD", "OPERATOR_APPROVAL_SOURCE",
)
_CURRENT_BUILDER_FIELDS = (
    *BUILDER_PACKET_FIELDS, "in_scope", "out_of_scope", "verification_evidence",
    "acceptance_evidence", "post_build_audit",
)
_SCAFFOLD_LINE = re.compile(
    r"^[ \t]*(" + "|".join(map(re.escape, REQUIRED_SCAFFOLD_SECTIONS)) + r")[ \t]*$",
    re.MULTILINE,
)
_FIELD_LINE = re.compile(r"^[ \t]*[-•][ \t]*([\w]+)[ \t]*:[ \t]*(.*)$", re.MULTILINE)


def _declared_version(text: str, issues: list[ValidationIssue]) -> str | None:
    block = "ORCHESTRATION_METADATA"
    if len(re.findall(r"^[ \t]*ORCHESTRATION_METADATA[ \t]*$", text, re.MULTILINE)) != 1:
        issues.append(ValidationIssue(Severity.ERROR, block, f"Expected exactly one {block} block."))
        return None
    metadata = _extract_block_text(text, block)
    if not metadata or not metadata.strip():
        issues.append(ValidationIssue(Severity.ERROR, block, "Metadata block is empty."))
        return None
    declarations: list[str] = re.findall(
        r"^[ \t]*[-•][ \t]*MPO_SPEC_VERSION\b([^\n]*)$", metadata, re.IGNORECASE | re.MULTILINE,
    )
    if len(declarations) != 1 or not declarations[0].lstrip().startswith(":"):
        issues.append(ValidationIssue(Severity.ERROR, block, "Expected one MPO_SPEC_VERSION field."))
        return None
    version = declarations[0].lstrip()[1:].strip()
    if version not in {"1.1", "1.2", "1.3"}:
        issues.append(ValidationIssue(Severity.ERROR, block, f"Unsupported MPO_SPEC_VERSION: {version!r}"))
        return None
    return version


def _check_block_fields(
    text: str,
    block: str,
    required: tuple[str, ...],
    *,
    current: bool,
) -> list[ValidationIssue]:
    content = _extract_block_text(text, block)
    if content is None:
        return [ValidationIssue(Severity.ERROR, block, f"Missing required block: {block}")]
    if not content.strip():
        return [ValidationIssue(Severity.ERROR, block, f"Block {block} is present but empty.")]
    issues: list[ValidationIssue] = []
    fields: dict[str, list[str]] = {}
    if current:
        for name, value in _FIELD_LINE.findall(content):
            fields.setdefault(name.lower(), []).append(value.strip())
    for name in required:
        if current:
            values = fields.get(name.lower(), [])
            if len(values) != 1 or not values[0]:
                issues.append(ValidationIssue(Severity.ERROR, block, f"Expected one nonempty field: {name}"))
            elif name == "BASE_COMMIT" and not re.fullmatch(r"[0-9a-fA-F]{40}", values[0]):
                issues.append(ValidationIssue(Severity.ERROR, block, "BASE_COMMIT must be a full 40-hex commit ID."))
        elif not re.search(rf"[-•]\s*{re.escape(name)}\s*:", content, re.IGNORECASE):
            # Historical builder packets may place values on following lines.
            issues.append(ValidationIssue(Severity.ERROR, block, f"Missing required field: {name}"))
    return issues


def _find_execution_block_issues(text: str, *, current: bool) -> list[ValidationIssue]:
    if "[Execution]" not in text:
        return []
    if current:
        sections = list(_SCAFFOLD_LINE.finditer(text))
        if tuple(part[1] for part in sections) != REQUIRED_SCAFFOLD_SECTIONS:
            return [ValidationIssue(Severity.ERROR, "scaffold", "Expected each scaffold section once, in order.")]
        text = text[sections[2].end():sections[3].start()]

    builder = "BUILDER_PACKET"
    if (
        not current and _extract_block_text(text, builder) is None
        and _extract_block_text(text, "CLAUDE_CODE_BUILD_PACKET") is not None
    ):
        builder = "CLAUDE_CODE_BUILD_PACKET"
    blocks = {
        "ORCHESTRATION_METADATA": _CURRENT_METADATA_FIELDS if current else ORCHESTRATION_METADATA_FIELDS,
        "LAST_REVIEW_NOTE": LAST_REVIEW_NOTE_FIELDS,
        "CONSENSUS_LEDGER": ("ChatGPT", "Workspace", "Operator") if current else CONSENSUS_LEDGER_FIELDS,
        builder: _CURRENT_BUILDER_FIELDS if current else BUILDER_PACKET_FIELDS,
    }
    issues = []
    for block, required in blocks.items():
        if current and len(re.findall(rf"^[ \t]*{block}[ \t]*$", text, re.MULTILINE)) > 1:
            issues.append(ValidationIssue(Severity.ERROR, block, f"Duplicate block: {block}"))
        issues.extend(_check_block_fields(text, block, required, current=current))
    return issues


def validate_packet(text: str) -> PacketValidationResult:
    """Validate a raw handoff packet according to its declared MPO format.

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

    text = text.replace("\r\n", "\n")
    issues = _find_scaffold_issues(text)
    version = _declared_version(text, issues)
    if version is not None:
        issues.extend(_find_execution_block_issues(text, current=version == "1.3"))

    has_errors = any(i.severity == Severity.ERROR for i in issues)
    return PacketValidationResult(
        valid=not has_errors,
        issues=tuple(issues),
    )
