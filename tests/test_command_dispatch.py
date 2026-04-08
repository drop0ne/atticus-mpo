"""tests/test_command_dispatch.py — operator command dispatch."""
from __future__ import annotations

from core.types import ProgramSettings, Role, Speaker, Turn
from services.command_dispatch import (
    CommandContext,
    dispatch,
    is_command,
    list_commands,
)


class TestIsCommand:
    def test_recognizes_help(self) -> None:
        assert is_command("/help") is True

    def test_recognizes_env(self) -> None:
        assert is_command("/env") is True

    def test_recognizes_fresh(self) -> None:
        assert is_command("/fresh") is True

    def test_recognizes_cells(self) -> None:
        assert is_command("/cells") is True

    def test_recognizes_knobs(self) -> None:
        assert is_command("/knobs") is True

    def test_recognizes_quantize(self) -> None:
        assert is_command("/quantize") is True

    def test_recognizes_rehydrate(self) -> None:
        assert is_command("/rehydrate") is True

    def test_recognizes_avm(self) -> None:
        assert is_command("/avm") is True

    def test_recognizes_sa_test(self) -> None:
        assert is_command("/sa_test") is True

    def test_recognizes_context_occam(self) -> None:
        assert is_command("/context_occam") is True

    def test_rejects_plain_text(self) -> None:
        assert is_command("hello world") is False

    def test_rejects_unknown_command(self) -> None:
        assert is_command("/nonexistent_xyz_99") is False

    def test_rejects_empty(self) -> None:
        assert is_command("") is False

    def test_case_insensitive(self) -> None:
        assert is_command("/HELP") is True
        assert is_command("/Help") is True

    def test_with_args(self) -> None:
        assert is_command("/fresh --verbose") is True

    def test_leading_whitespace(self) -> None:
        assert is_command("  /help") is True


class TestDispatch:
    def test_help_lists_commands(self) -> None:
        result = dispatch("/help")
        assert "ATTICUS commands:" in result
        assert "/help" in result
        assert "/env" in result
        assert "/fresh" in result

    def test_env_shows_version(self) -> None:
        result = dispatch("/env")
        assert "ATTICUS Environment" in result
        assert "Architecture:" in result
        assert "64-bit:" in result

    def test_fresh_shows_cache_status(self) -> None:
        result = dispatch("/fresh")
        assert "Freshness Check" in result
        assert "Model cache:" in result

    def test_cells_without_registry(self) -> None:
        result = dispatch("/cells")
        assert "not available" in result

    def test_cells_with_registry(self) -> None:
        from core.memory_cells import get_registry

        registry = get_registry()
        result = dispatch("/cells", cell_registry=registry)
        assert "Memory Cells" in result
        assert "Packs" in result

    def test_knobs_without_config(self) -> None:
        result = dispatch("/knobs")
        assert "not available" in result

    def test_knobs_with_config(self) -> None:
        cfg = ProgramSettings()
        result = dispatch("/knobs", config=cfg)
        assert "SAFEGUARD Knobs" in result
        assert "Turn policy:" in result

    def test_quantize_outputs_json(self) -> None:
        cfg = ProgramSettings()
        turns = (
            Turn(speaker=Speaker.USER, role=Role.USER, text="alpha"),
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="beta"),
        )
        result = dispatch("/quantize", config=cfg, transcript=turns, session_id="sess-1")
        assert result.startswith("```json")
        assert '"atticus_version"' in result
        assert '"session_id": "sess-1"' in result

    def test_quantize_excludes_secrets(self) -> None:
        cfg = ProgramSettings()
        result = dispatch("/quantize", config=cfg)
        assert "openai_key" not in result
        assert "anthropic_key" not in result
        assert "gemini_key" not in result
        assert "REDACTED" not in result

    def test_quantize_includes_version(self) -> None:
        result = dispatch("/quantize")
        assert '"atticus_version"' in result

    def test_rehydrate_returns_stub_message(self) -> None:
        result = dispatch("/rehydrate")
        assert "Rehydration not yet supported" in result
        assert "Required header fields" in result

    def test_avm_without_transcript(self) -> None:
        result = dispatch("/avm")
        assert "No transcript available" in result

    def test_avm_with_transcript(self) -> None:
        turns = (
            Turn(speaker=Speaker.USER, role=Role.USER, text="hello world" * 5),
            Turn(speaker=Speaker.ANTHROPIC, role=Role.ASSISTANT, text="response text" * 6),
        )
        result = dispatch("/avm 2", transcript=turns)
        assert "Turns analyzed: 2" in result
        assert "Speaker distribution:" in result

    def test_sa_test_denies_self_awareness(self) -> None:
        result = dispatch("/sa_test")
        assert "no evidence of self-awareness" in result.lower()
        assert "must not claim self-awareness" in result.lower()

    def test_sa_test_includes_timestamps(self) -> None:
        result = dispatch("/sa_test")
        assert "UTC timestamp:" in result
        assert "Local timestamp:" in result

    def test_context_occam_without_config(self) -> None:
        result = dispatch("/context_occam")
        assert "Context window utilization: unknown" in result

    def test_context_occam_reports_turn_count(self) -> None:
        cfg = ProgramSettings(context_turns=10)
        turns = tuple(
            Turn(
                speaker=Speaker.USER if i % 2 == 0 else Speaker.OPENAI,
                role=Role.USER if i % 2 == 0 else Role.ASSISTANT,
                text=f"turn {i}",
            )
            for i in range(4)
        )
        result = dispatch("/context_occam", config=cfg, transcript=turns)
        assert "Total context turns: 4" in result
        assert "Context window utilization: 4/10" in result

    def test_unknown_command_lists_available(self) -> None:
        result = dispatch("/nonexistent_xyz_99")
        assert "Unknown command" in result
        assert "Available:" in result

    def test_dispatch_passes_args(self) -> None:
        from services.command_dispatch import register

        captured: list[tuple[str, ...]] = []

        def _test_handler(ctx: CommandContext) -> str:
            captured.append(ctx.args)
            return "ok"

        register("_test_args", _test_handler, "test")
        dispatch("/_test_args foo bar baz")
        assert captured == [("foo", "bar", "baz")]


class TestListCommands:
    def test_returns_sorted(self) -> None:
        commands = list_commands()
        names = [c.name for c in commands]
        assert names == sorted(names)

    def test_all_builtins_present(self) -> None:
        names = {c.name for c in list_commands()}
        assert {
            "help",
            "env",
            "fresh",
            "cells",
            "knobs",
            "quantize",
            "rehydrate",
            "avm",
            "sa_test",
            "context_occam",
        }.issubset(names)
