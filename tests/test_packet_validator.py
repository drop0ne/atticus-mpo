"""
tests/test_packet_validator.py
──────────────────────────────
Unit tests for core/packet_validator.py (MPO-HARDEN-001).
"""
from __future__ import annotations

import pytest

from core.packet_validator import (
    Severity,
    ValidationIssue,
    validate_packet,
)

# ── Fixtures ────────────────────────────────────────────────────────

MINIMAL_VALID_PACKET = """\
[Signal Intake]
Acknowledged.

[Plan & DoD]
Plan stated.

[Execution]

ORCHESTRATION_METADATA
- MPO_SPEC_VERSION: 1.1
- PACKET_ID: ORCH-20260405-001
- REPO: drop0ne/atticus-mpo
- BASE_BRANCH: release/stable
- TARGET_BRANCH: feature/2026-04-05-packet-validator
- TASK_CLASS: infra
- OPERATOR: Jake
- CONSENSUS_STATUS: APPROVED_FOR_BUILD
- WRITER_OF_RECORD: Claude Code

LAST_REVIEW_NOTE
- reviewer: ChatGPT
- assessment: pass

CONSENSUS_LEDGER
- ChatGPT: pass
- ClaudeReview: pass
- Gemini: pass
- Operator: approved

BUILDER_PACKET
- objective: Build the validator
- files_expected_to_change: core/packet_validator.py
- acceptance_criteria: Tests pass

[Verification]
All gates pass.

[Final]
Artifacts delivered.

[Backlog / Next]
Next sprint TBD.
"""

PACKET_WITH_CLAUDE_CODE_BUILD_PACKET = MINIMAL_VALID_PACKET.replace(
    "BUILDER_PACKET", "CLAUDE_CODE_BUILD_PACKET"
)


# ── Valid packet tests ──────────────────────────────────────────────


class TestValidPacket:
    def test_minimal_valid_packet_passes(self) -> None:
        result = validate_packet(MINIMAL_VALID_PACKET)
        assert result.valid is True
        assert len(result.issues) == 0

    def test_claude_code_build_packet_alias_accepted(self) -> None:
        result = validate_packet(PACKET_WITH_CLAUDE_CODE_BUILD_PACKET)
        assert result.valid is True

    def test_summary_for_valid_packet(self) -> None:
        result = validate_packet(MINIMAL_VALID_PACKET)
        assert result.summary() == "Packet is valid."


# ── Empty / blank input ─────────────────────────────────────────────


class TestEmptyInput:
    def test_empty_string(self) -> None:
        result = validate_packet("")
        assert result.valid is False
        assert any("empty" in i.message.lower() for i in result.issues)

    def test_whitespace_only(self) -> None:
        result = validate_packet("   \n\n  ")
        assert result.valid is False


# ── Missing scaffold sections ───────────────────────────────────────


class TestMissingScaffoldSections:
    @pytest.mark.parametrize("section", [
        "[Signal Intake]",
        "[Plan & DoD]",
        "[Execution]",
        "[Verification]",
        "[Final]",
        "[Backlog / Next]",
    ])
    def test_missing_single_section(self, section: str) -> None:
        broken = MINIMAL_VALID_PACKET.replace(section, "")
        result = validate_packet(broken)
        assert result.valid is False
        assert any(
            section in i.message and i.severity == Severity.ERROR
            for i in result.issues
        )

    def test_missing_multiple_sections(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace("[Signal Intake]", "").replace("[Final]", "")
        result = validate_packet(broken)
        assert result.valid is False
        error_messages = " ".join(i.message for i in result.issues)
        assert "[Signal Intake]" in error_messages
        assert "[Final]" in error_messages


# ── Missing or empty blocks ─────────────────────────────────────────


class TestMissingBlocks:
    def test_missing_orchestration_metadata(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace("ORCHESTRATION_METADATA", "SOME_OTHER_BLOCK")
        result = validate_packet(broken)
        assert result.valid is False
        assert any("ORCHESTRATION_METADATA" in i.message for i in result.issues)

    def test_missing_consensus_ledger(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace("CONSENSUS_LEDGER", "SOME_OTHER_BLOCK")
        result = validate_packet(broken)
        assert result.valid is False
        assert any("CONSENSUS_LEDGER" in i.message for i in result.issues)

    def test_missing_last_review_note(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace("LAST_REVIEW_NOTE", "SOME_OTHER_BLOCK")
        result = validate_packet(broken)
        assert result.valid is False
        assert any("LAST_REVIEW_NOTE" in i.message for i in result.issues)

    def test_missing_builder_packet_and_alias(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace("BUILDER_PACKET", "SOME_OTHER_BLOCK")
        result = validate_packet(broken)
        assert result.valid is False
        assert any("BUILDER_PACKET" in i.message for i in result.issues)

    def test_empty_orchestration_metadata(self) -> None:
        # Replace the metadata block content with nothing.
        broken = MINIMAL_VALID_PACKET.replace(
            "ORCHESTRATION_METADATA\n- MPO_SPEC_VERSION: 1.1\n"
            "- PACKET_ID: ORCH-20260405-001\n"
            "- REPO: drop0ne/atticus-mpo\n"
            "- BASE_BRANCH: release/stable\n"
            "- TARGET_BRANCH: feature/2026-04-05-packet-validator\n"
            "- TASK_CLASS: infra\n"
            "- OPERATOR: Jake\n"
            "- CONSENSUS_STATUS: APPROVED_FOR_BUILD\n"
            "- WRITER_OF_RECORD: Claude Code",
            "ORCHESTRATION_METADATA\n",
        )
        result = validate_packet(broken)
        assert result.valid is False
        assert any("empty" in i.message.lower() for i in result.issues)


# ── Missing required fields ─────────────────────────────────────────


class TestMissingFields:
    def test_missing_operator_in_consensus_ledger(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace("- Operator: approved\n", "")
        result = validate_packet(broken)
        assert result.valid is False
        assert any(
            "Operator" in i.message and i.section == "CONSENSUS_LEDGER"
            for i in result.issues
        )

    def test_missing_packet_id_in_metadata(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace(
            "- PACKET_ID: ORCH-20260405-001\n", ""
        )
        result = validate_packet(broken)
        assert result.valid is False
        assert any(
            "PACKET_ID" in i.message and i.section == "ORCHESTRATION_METADATA"
            for i in result.issues
        )

    def test_missing_reviewer_in_last_review_note(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace("- reviewer: ChatGPT\n", "")
        result = validate_packet(broken)
        assert result.valid is False
        assert any(
            "reviewer" in i.message and i.section == "LAST_REVIEW_NOTE"
            for i in result.issues
        )

    def test_missing_objective_in_builder_packet(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace(
            "- objective: Build the validator\n", ""
        )
        result = validate_packet(broken)
        assert result.valid is False
        assert any(
            "objective" in i.message
            for i in result.issues
        )


# ── Summary output ──────────────────────────────────────────────────


class TestSummaryOutput:
    def test_summary_lists_errors(self) -> None:
        result = validate_packet("")
        summary = result.summary()
        assert "INVALID" in summary
        assert "[ERROR]" in summary

    def test_summary_is_human_readable(self) -> None:
        broken = MINIMAL_VALID_PACKET.replace("[Final]", "")
        result = validate_packet(broken)
        summary = result.summary()
        assert "[Final]" in summary
        assert "\n" in summary


# ── Result dataclass properties ─────────────────────────────────────


class TestResultDataclass:
    def test_result_is_frozen(self) -> None:
        result = validate_packet(MINIMAL_VALID_PACKET)
        with pytest.raises(AttributeError):
            result.valid = False  # type: ignore[misc]

    def test_issue_is_frozen(self) -> None:
        issue = ValidationIssue(
            severity=Severity.ERROR,
            section="test",
            message="test message",
        )
        with pytest.raises(AttributeError):
            issue.message = "changed"  # type: ignore[misc]


def _current_packet() -> str:
    """Build an unapproved v1.3 record independently of the checked-in example."""
    return (
        MINIMAL_VALID_PACKET.replace("MPO_SPEC_VERSION: 1.1", "MPO_SPEC_VERSION: 1.3")
        .replace("APPROVED_FOR_BUILD", "DRAFT")
        .replace(
            "- WRITER_OF_RECORD: Claude Code",
            "- WRITER_OF_RECORD: ChatGPT coding workspace\n"
            "- TEAMMATE_OF_RECORD: ChatGPT documentation teammate\n"
            "- OPERATOR_APPROVAL_SOURCE: Pending operator decision\n"
            "- BASE_COMMIT: 1234567890abcdef1234567890abcdef12345678",
        )
        .replace("- ClaudeReview: pass\n- Gemini: pass", "- Workspace: receipt pending")
        .replace("- Operator: approved", "- Operator: pending")
        .replace(
            "- acceptance_criteria: Tests pass",
            "- acceptance_criteria: Tests pass\n"
            "- in_scope: Validate handoff structure\n"
            "- out_of_scope: Runtime dispatch changes\n"
            "- verification_evidence: Not run\n"
            "- acceptance_evidence: Pending\n"
            "- post_build_audit: Pending",
        )
    )


class TestVersionedPackets:
    @pytest.mark.parametrize("version", ["1.1", "1.2"])
    @pytest.mark.parametrize("header", ["BUILDER_PACKET", "CLAUDE_CODE_BUILD_PACKET"])
    def test_preserves_legacy_formats(self, version: str, header: str) -> None:
        legacy = MINIMAL_VALID_PACKET.replace("MPO_SPEC_VERSION: 1.1", f"MPO_SPEC_VERSION: {version}")
        assert validate_packet(legacy.replace("BUILDER_PACKET", header)).valid
        assert not validate_packet(legacy.replace("- Gemini: pass", "")).valid

    def test_unapproved_current_packet_is_structurally_valid(self) -> None:
        packet = _current_packet().replace("\n", "\r\n")
        assert "ClaudeReview" not in packet and "Gemini" not in packet
        assert validate_packet(packet).issues == ()

    def test_current_repository_template(self) -> None:
        from pathlib import Path

        template = Path(__file__).resolve().parents[1] / "templates" / "PACKET_TEMPLATE.md"
        result = validate_packet(template.read_text(encoding="utf-8"))
        assert result.valid, result.summary()

    @pytest.mark.parametrize("field", [
        "BASE_COMMIT", "TEAMMATE_OF_RECORD", "WRITER_OF_RECORD", "OPERATOR_APPROVAL_SOURCE",
        "ChatGPT", "Workspace", "Operator", "in_scope", "out_of_scope",
        "verification_evidence", "acceptance_evidence", "post_build_audit",
    ])
    def test_required_current_fields(self, field: str) -> None:
        packet = "\n".join(line for line in _current_packet().splitlines() if not line.startswith(f"- {field}:"))
        result = validate_packet(packet)
        assert not result.valid
        assert any(field in issue.message for issue in result.issues)

    @pytest.mark.parametrize("value", ["", "HEAD", "123abcd", "6" * 39, "g" * 40, "6" * 41])
    def test_pinned_base_must_be_a_full_hex_id(self, value: str) -> None:
        packet = _current_packet().replace("1234567890abcdef1234567890abcdef12345678", value)
        assert not validate_packet(packet).valid

    @pytest.mark.parametrize("declaration", [
        "", "- MPO_SPEC_VERSION:", "- MPO_SPEC_VERSION: 1.4", "- MPO_SPEC_VERSION=1.3",
        "- MPO_SPEC_VERSION: 1.3.0", "- MPO_SPEC_VERSION: 1.1\n- MPO_SPEC_VERSION: 1.3",
        "- MPO_SPEC_VERSION: 1.1\n- MPO_SPEC_VERSION=1.3",
    ])
    def test_bad_declarations_never_use_legacy_validation(self, declaration: str) -> None:
        assert not validate_packet(MINIMAL_VALID_PACKET.replace("- MPO_SPEC_VERSION: 1.1", declaration)).valid

    def test_conflicting_metadata_blocks_rejected(self) -> None:
        assert not validate_packet(
            MINIMAL_VALID_PACKET + "\nORCHESTRATION_METADATA\n- MPO_SPEC_VERSION: 1.3"
        ).valid

    def test_current_builder_alias_rejected(self) -> None:
        assert not validate_packet(_current_packet().replace("BUILDER_PACKET", "CLAUDE_CODE_BUILD_PACKET")).valid

    def test_evidence_must_be_in_builder_block(self) -> None:
        evidence = "- verification_evidence: Not run"
        misplaced = _current_packet().replace(evidence, "").replace("[Verification]", f"[Verification]\n{evidence}")
        assert not validate_packet(misplaced).valid

    def test_embedded_or_duplicate_field_cannot_supply_role_identity(self) -> None:
        marker = "- TEAMMATE_OF_RECORD: ChatGPT documentation teammate"
        for replacement in ("example " + marker, marker + "\n" + marker, "- TEAMMATE_OF_RECORD: "):
            assert not validate_packet(_current_packet().replace(marker, replacement)).valid
