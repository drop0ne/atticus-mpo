"""Native settings page and dialog behavior, with deterministic storage callbacks."""
from __future__ import annotations

import os
from unittest.mock import Mock

import pytest

from core.errors import PersistenceError
from core.types import ProgramSettings, ProviderName, SecretStr

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QWidget

from ui.qt_provider_settings import ProviderSettingsDialog


@pytest.fixture
def parent():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    yield window
    window.close()
    app.processEvents()


def test_apply_cancel_preserves_accepted_settings_and_secret(parent):
    cfg = ProgramSettings(openai_key=SecretStr("configured-fixture"))
    apply, save = Mock(), Mock()
    dialog = ProviderSettingsDialog(cfg, parent, apply=apply, save=save)
    provider = dialog.pages[ProviderName.OPENAI]
    assert provider.connection.text() == ""
    provider.model.setCurrentText("first-model")
    provider.prompt.setPlainText("First prompt")
    dialog.execution.stream.setChecked(False)
    dialog.execution.tokens.setText("2048")
    dialog.execution.context.setText("7")
    dialog.execution.timeout.setText("90")
    dialog.execution.spend.setText("0.5")
    dialog.apply_button.click()
    draft, = apply.call_args.args
    assert draft.openai_model == "first-model"
    assert draft.openai_system_prompt == "First prompt"
    assert draft.openai_key is cfg.openai_key
    assert draft.openai_pcfg == cfg.openai_pcfg
    assert (draft.max_output_tokens, draft.context_turns, draft.ollama_timeout_seconds) == (2048, 7, 90)
    assert draft.max_spend_usd == 0.5 and not draft.stream
    assert draft.active_pack_id == cfg.active_pack_id and draft.objective == cfg.objective
    assert "for this run" in dialog.feedback.text()
    provider.model.setCurrentText("cancelled-model")
    dialog.reject()
    apply.assert_called_once()
    save.assert_not_called()
    assert draft.openai_model == "first-model"


def test_apply_new_key_then_save_blank_keeps_replacement(parent):
    apply, save = Mock(), Mock()
    dialog = ProviderSettingsDialog(ProgramSettings(), parent, apply=apply, save=save)
    api_field = dialog.pages[ProviderName.GEMINI].connection
    api_field.setText("new-fixture")
    dialog.apply_button.click()
    assert api_field.text() == ""
    assert "new-fixture" not in api_field.placeholderText()
    dialog.save_button.click()
    assert dialog.result() == dialog.DialogCode.Accepted
    draft, = save.call_args.args
    assert draft.gemini_key.get_secret() == "new-fixture"
    save.assert_called_once()


@pytest.mark.parametrize(("field", "value"), [
    ("spend", "NaN"), ("spend", "-1"), ("tokens", "0"), ("context", "1.5"), ("timeout", "inf"),
])
def test_invalid_input_stays_editable_without_application(parent, field, value):
    apply, save = Mock(), Mock()
    dialog = ProviderSettingsDialog(ProgramSettings(), parent, apply=apply, save=save)
    widget = getattr(dialog.execution, field)
    widget.setText(value)
    dialog.save_button.click()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert widget.text() == value
    assert dialog.feedback.text()
    apply.assert_not_called()
    save.assert_not_called()


def test_failed_save_retains_draft_for_retry_and_shows_safe_error(parent):
    save = Mock(side_effect=[PersistenceError("Could not store credentials.", detail="private fixture detail"), None])
    apply = Mock()
    dialog = ProviderSettingsDialog(ProgramSettings(), parent, apply=apply, save=save)
    page = dialog.pages[ProviderName.ANTHROPIC]
    page.connection.setText("replacement-fixture")
    page.model.setCurrentText("model-fixture")
    dialog.save_button.click()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialog.feedback.text() == "Could not store credentials."
    assert page.model.currentText() == "model-fixture"
    assert page.connection.text() == "replacement-fixture"
    dialog.save_button.click()
    assert dialog.result() == dialog.DialogCode.Accepted
    assert page.connection.text() == ""
    assert save.call_count == 2
    apply.assert_not_called()


def test_auto_order_cap_and_stop_phrase_apply_save_cancel(parent):
    from services.settings_controller import SettingsController

    controller = SettingsController()
    applied, saved = Mock(wraps=controller.apply_native_draft), Mock()
    cfg = ProgramSettings(participant_order=("openai", "gemini", "openai"))
    dialog = ProviderSettingsDialog(cfg, parent, apply=applied, save=saved)
    page = dialog.execution
    page.order.setCurrentRow(1)
    page.earlier.click()
    page.cap.setText("4")
    page.stop_phrase.setText("Enough")
    dialog.apply_button.click()
    accepted = controller.settings
    assert accepted.participant_order == ("gemini", "openai", "anthropic", "ollama")
    assert accepted.max_bridge_turns == 4 and accepted.stop_phrase == "Enough"
    page.later.click()
    page.cap.setText("2")
    dialog.reject()
    saved.assert_not_called()
    assert controller.settings == accepted
    reopened = ProviderSettingsDialog(accepted, parent, apply=applied, save=saved)
    assert reopened.execution.cap.text() == "4"
    assert reopened.execution.stop_phrase.text() == "Enough"
    assert reopened.execution.order.item(0).text() == "gemini"
    reopened.execution.stop_phrase.clear()
    reopened.save_button.click()
    save_draft, = saved.call_args.args
    assert save_draft.stop_phrase == "" and save_draft.participant_order == accepted.participant_order
