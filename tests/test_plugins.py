"""tests/test_plugins.py — plugin contract and safety tests."""
from __future__ import annotations

import pytest

from core.types import Role, Speaker, Turn
from plugins.builtins.code_runner_plugin import CodeRunnerPlugin
from plugins.builtins.echo_plugin import EchoPlugin
from plugins.builtins.word_count_plugin import WordCountPlugin
from plugins.registry import PLUGIN_REGISTRY, get_plugin, list_plugin_infos


def _turns() -> list[Turn]:
    return [Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="some model output")]


class TestPluginContract:
    """All plugins must satisfy the base contract: never raise, always return PluginResult."""

    @pytest.mark.parametrize("name", list(PLUGIN_REGISTRY.keys()))
    def test_run_never_raises(self, name: str) -> None:
        plugin = get_plugin(name)
        result = plugin.run(_turns(), "last text", code_runner_enabled=False)
        assert result is not None
        assert isinstance(result.plugin_name, str)
        assert isinstance(result.output, str)
        assert isinstance(result.success, bool)

    @pytest.mark.parametrize("name", list(PLUGIN_REGISTRY.keys()))
    def test_info_is_typed(self, name: str) -> None:
        cls = PLUGIN_REGISTRY[name]
        info = cls.info()
        assert info.name == name
        assert isinstance(info.description, str)


class TestEchoPlugin:
    def test_echoes_first_200_chars(self) -> None:
        plugin = EchoPlugin()
        text = "x" * 300
        result = plugin.run([], text)
        assert result.success
        assert "..." in result.output
        assert len(result.output) < 300

    def test_short_text_no_ellipsis(self) -> None:
        plugin = EchoPlugin()
        result = plugin.run([], "hello")
        assert "..." not in result.output


class TestWordCountPlugin:
    def test_counts(self) -> None:
        plugin = WordCountPlugin()
        text = "one two three\n```python\ncode\n```"
        result = plugin.run([], text)
        assert result.success
        expected_words = len(text.split())
        assert f"words={expected_words}" in result.output
        assert "code_blocks≈1" in result.output

    def test_empty_text(self) -> None:
        plugin = WordCountPlugin()
        result = plugin.run([], "")
        assert result.success
        assert "words=0" in result.output


class TestCodeRunnerPlugin:
    def test_ui_gate_closed_by_default(self) -> None:
        """No execution when code_runner_enabled=False (UI gate closed)."""
        plugin = CodeRunnerPlugin()
        result = plugin.run([], "```python\nprint('hi')\n```", code_runner_enabled=False)
        assert not result.success
        assert result.error == "ui_gate_closed"

    def test_env_gate_closed_without_env_var(self) -> None:
        """UI gate open but env var not set → env_gate_closed."""
        plugin = CodeRunnerPlugin()
        # Neither ATTICUS nor WORKBENCH env gate is set in the test environment
        result = plugin.run([], "```python\nprint('hi')\n```", code_runner_enabled=True)
        assert not result.success
        assert result.error == "env_gate_closed"

    def test_no_code_block_with_both_gates_open(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WORKBENCH_ENABLE_CODE_RUNNER", "1")
        plugin = CodeRunnerPlugin()
        result = plugin.run([], "no code here", code_runner_enabled=True)
        assert not result.success
        assert result.error == "no_code_block"

    def test_runs_with_atticus_env_gate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ATTICUS_ENABLE_CODE_RUNNER", "1")
        plugin = CodeRunnerPlugin()
        result = plugin.run([], "```python\nprint('atticus gate')\n```", code_runner_enabled=True)
        assert result.success
        assert "atticus gate" in result.output

    def test_runs_simple_code_with_both_gates_open(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WORKBENCH_ENABLE_CODE_RUNNER", "1")
        plugin = CodeRunnerPlugin()
        result = plugin.run([], "```python\nprint('hello runner')\n```", code_runner_enabled=True)
        assert result.success
        assert "hello runner" in result.output

    def test_exit_nonzero_with_both_gates_open(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WORKBENCH_ENABLE_CODE_RUNNER", "1")
        plugin = CodeRunnerPlugin()
        result = plugin.run([], "```python\nimport sys\nsys.exit(1)\n```", code_runner_enabled=True)
        assert not result.success

    def test_timeout_with_both_gates_open(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WORKBENCH_ENABLE_CODE_RUNNER", "1")
        plugin = CodeRunnerPlugin()
        plugin.TIMEOUT = 1  # type: ignore[attr-defined]
        result = plugin.run(
            [], "```python\nimport time\ntime.sleep(10)\n```", code_runner_enabled=True
        )
        assert not result.success
        assert result.error == "timeout"

    def test_requires_code_runner_flag_in_info(self) -> None:
        assert CodeRunnerPlugin.info().requires_code_runner is True

    def test_env_gate_respects_monkeypatch_unset(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify env gate is closed when env var is removed."""
        monkeypatch.delenv("WORKBENCH_ENABLE_CODE_RUNNER", raising=False)
        plugin = CodeRunnerPlugin()
        result = plugin.run([], "```python\nprint('x')\n```", code_runner_enabled=True)
        assert result.error == "env_gate_closed"

    def test_legacy_sandbox_enabled_alias(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """sandbox_enabled=True still triggers UI gate (migration compat)."""
        monkeypatch.setenv("WORKBENCH_ENABLE_CODE_RUNNER", "1")
        plugin = CodeRunnerPlugin()
        result = plugin.run(
            [], "```python\nprint('compat')\n```",
            sandbox_enabled=True, code_runner_enabled=False,
        )
        # sandbox_enabled acts as alias → should proceed past UI gate
        assert result.success
        assert "compat" in result.output


class TestPluginRegistry:
    def test_list_plugin_infos_typed(self) -> None:
        infos = list_plugin_infos()
        assert len(infos) >= 3
        for info in infos:
            assert info.name
            assert info.description

    def test_get_unknown_plugin_raises(self) -> None:
        from core.errors import PluginError
        with pytest.raises(PluginError):
            get_plugin("nonexistent_plugin_xyz")

    def test_code_runner_replaces_python_sandbox(self) -> None:
        """code_runner is in registry; python_sandbox is not."""
        assert "code_runner" in PLUGIN_REGISTRY
        assert "python_sandbox" not in PLUGIN_REGISTRY
