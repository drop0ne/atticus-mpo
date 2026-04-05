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
