"""Native editor for provider connections and bounded provider execution."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from math import isfinite

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.errors import WorkbenchError
from core.types import ProgramSettings, ProviderName, SecretStr
from providers.model_catalog import ModelCatalogService
from services.bridge_run import MAX_AUTO_TURNS
from services.orchestrator import TurnPolicy


class ProviderPage(QWidget):
    """Widgets for one provider. Stored secrets are never placed in a text field."""

    def __init__(self, provider: ProviderName, settings: ProgramSettings,
                 model_ids: list[str]) -> None:
        super().__init__()
        self.provider = provider
        form = QFormLayout(self)
        self.enabled = QCheckBox("&Enable provider")
        self.enabled.setChecked(provider.value in settings.enabled_providers)
        form.addRow(self.enabled)

        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(model_ids)
        self.model.setCurrentText(settings.model_for(provider))
        form.addRow("&Model ID", self.model)

        self.connection = QLineEdit()
        if provider == ProviderName.OLLAMA:
            self.connection.setText(settings.ollama_endpoint)
            form.addRow("&Endpoint", self.connection)
        else:
            self.connection.setEchoMode(QLineEdit.EchoMode.Password)
            self.reset_credential_editor(settings)
            form.addRow("API &key", self.connection)
        self.prompt = QPlainTextEdit()
        self.prompt.setPlainText(settings.system_prompt_for(provider))
        self.prompt.setTabChangesFocus(True)
        form.addRow("System &prompt", self.prompt)

    def key(self, baseline: ProgramSettings) -> SecretStr:
        value = self.connection.text().strip()
        return SecretStr(value) if value else baseline.key_for(self.provider)

    def reset_credential_editor(self, accepted: ProgramSettings) -> None:
        if self.provider != ProviderName.OLLAMA:
            self.connection.clear()
            self.connection.setPlaceholderText(
                "Key configured — leave blank to keep it" if accepted.key_for(self.provider) else ""
            )


class ExecutionPage(QWidget):
    """Run settings shared by manual, Bridge Step and Bridge Auto."""

    def __init__(self, settings: ProgramSettings) -> None:
        super().__init__()
        form = QFormLayout(self)
        self.policy = QComboBox()
        self.policy.addItem("Single", TurnPolicy.SINGLE.value)
        self.policy.addItem("Bridge", TurnPolicy.BRIDGE.value)
        # Retain policies selected elsewhere without advertising new execution modes.
        if self.policy.findData(settings.turn_policy) == -1:
            self.policy.addItem(f"{settings.turn_policy} (existing policy)", settings.turn_policy)
        self.policy.setCurrentIndex(self.policy.findData(settings.turn_policy))
        form.addRow("Turn &policy", self.policy)

        self.starter = QComboBox()
        for provider in ProviderName:
            self.starter.addItem(provider.value, provider.value)
        self.starter.setCurrentIndex(self.starter.findData(settings.starter_provider))
        form.addRow("Bridge &starter", self.starter)
        self.order = QListWidget()
        self.order.setAccessibleName("Bridge Auto participant order")
        known = [p.value for p in ProviderName]
        preferred = [p for p in settings.participant_order if p in known]
        self.order.addItems(list(dict.fromkeys([*preferred, *known])))
        self.order.setFixedHeight(self.order.sizeHintForRow(0) * self.order.count()
                                  + self.order.frameWidth() * 2)
        order_layout = QVBoxLayout()
        order_layout.addWidget(self.order)
        buttons = QHBoxLayout()
        self.earlier = QPushButton("Move earlier")
        self.later = QPushButton("Move later")
        for button in (self.earlier, self.later):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        self.earlier.clicked.connect(lambda: self._move(-1))
        self.later.clicked.connect(lambda: self._move(1))
        self.order.currentRowChanged.connect(self._update_order_buttons)
        self.order.setCurrentRow(0)
        order_layout.addLayout(buttons)
        form.addRow("Auto participant order", order_layout)
        self.order.setToolTip("Enabled providers rotate in this order, beginning with the Bridge starter.")
        self.cap = QLineEdit(str(settings.max_bridge_turns))
        form.addRow(f"Auto turn limit (1-{MAX_AUTO_TURNS})", self.cap)
        self.stop_phrase = QLineEdit(settings.stop_phrase)
        self.stop_phrase.setToolTip("A matching line ends Auto after the response is saved. [[DONE]] always ends Auto on its own line.")
        form.addRow("Auto stop phrase", self.stop_phrase)
        self.stream = QCheckBox("Stream response text")
        self.stream.setChecked(settings.stream)
        form.addRow(self.stream)
        self.tokens = QLineEdit(str(settings.max_output_tokens))
        form.addRow("Ma&ximum output tokens", self.tokens)
        self.context = QLineEdit(str(settings.context_turns))
        form.addRow("&Context turns", self.context)
        self.spend = QLineEdit("" if settings.max_spend_usd is None else str(settings.max_spend_usd))
        self.spend.setPlaceholderText("Unlimited")
        form.addRow("Session spend limit (&USD)", self.spend)
        self.timeout = QLineEdit(str(settings.ollama_timeout_seconds))
        form.addRow("Ollama &timeout (seconds)", self.timeout)

    def _update_order_buttons(self, index: int) -> None:
        self.earlier.setEnabled(index > 0)
        self.later.setEnabled(0 <= index < self.order.count() - 1)

    def _move(self, delta: int) -> None:
        source = self.order.currentRow()
        target = source + delta
        if source >= 0 and 0 <= target < self.order.count():
            item = self.order.takeItem(source)
            self.order.insertItem(target, item)
            self.order.setCurrentRow(target)
            self._update_order_buttons(target)

    def read(self, baseline: ProgramSettings) -> ProgramSettings:
        try:
            turn_limit = int(self.cap.text())
        except ValueError:
            raise ValueError(f"Enter a whole Auto turn limit from 1 to {MAX_AUTO_TURNS}.") from None
        try:
            tokens = int(self.tokens.text())
            context = int(self.context.text())
        except ValueError:
            tokens = context = 0
        if min(context, tokens) < 1:
            raise ValueError("Maximum output tokens and context turns must be positive whole numbers.")
        try:
            spend = float(self.spend.text()) if self.spend.text().strip() else None
        except ValueError:
            raise ValueError("Enter a nonnegative spend limit in USD or leave the field blank.") from None
        if spend is not None and (not isfinite(spend) or spend < 0):
            raise ValueError("Enter a finite, nonnegative spend limit in USD.")
        try:
            timeout = float(self.timeout.text())
        except ValueError:
            timeout = 0.0
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("Enter a finite, positive Ollama timeout in seconds.")
        return replace(
            baseline, turn_policy=self.policy.currentData(),
            starter_provider=ProviderName(self.starter.currentData()), stream=self.stream.isChecked(),
            max_output_tokens=tokens, context_turns=context, max_spend_usd=spend,
            ollama_timeout_seconds=timeout, max_bridge_turns=turn_limit,
            participant_order=tuple(self.order.item(i).text() for i in range(self.order.count())),
            stop_phrase=self.stop_phrase.text().strip(),
        )


class ProviderSettingsDialog(QDialog):
    def __init__(self, settings: ProgramSettings, parent: QWidget, *,
                 apply: Callable[[ProgramSettings], None], save: Callable[[ProgramSettings], None]) -> None:
        super().__init__(parent)
        self._accepted = settings
        self._apply = apply
        self._save = save
        self.setWindowTitle("Settings")
        self.resize(640, 460)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        self.execution = ExecutionPage(settings)
        execution_scroll = QScrollArea()
        execution_scroll.setWidgetResizable(True)
        execution_scroll.setWidget(self.execution)
        tabs.addTab(execution_scroll, "Execution")
        self.pages: dict[ProviderName, ProviderPage] = {}
        catalog = ModelCatalogService()
        for provider in ProviderName:
            # With no credentials, this is a local cache or bundled catalog read.
            models = [option.model_id for option in catalog.get_models(provider).models]
            page = ProviderPage(provider, settings, models)
            self.pages[provider] = page
            tabs.addTab(page, provider.value)

        self.feedback = QLabel("Apply uses these settings for this run. Save also stores them for future launches.")
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        button = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(button.Apply | button.Save | button.Cancel)
        self.apply_button = self.buttons.button(button.Apply)
        self.save_button = self.buttons.button(button.Save)
        self.apply_button.clicked.connect(self.apply)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _draft(self) -> ProgramSettings:
        baseline = self.execution.read(self._accepted)
        openai, anthropic, gemini, ollama = (self.pages[p] for p in (
            ProviderName.OPENAI, ProviderName.ANTHROPIC, ProviderName.GEMINI, ProviderName.OLLAMA,
        ))
        return replace(
            baseline,
            enabled_providers=tuple(p.value for p, page in self.pages.items() if page.enabled.isChecked()),
            openai_key=openai.key(baseline), anthropic_key=anthropic.key(baseline), gemini_key=gemini.key(baseline),
            ollama_endpoint=ollama.connection.text().strip(),
            openai_model=openai.model.currentText().strip(),
            anthropic_model=anthropic.model.currentText().strip(),
            gemini_model=gemini.model.currentText().strip(),
            ollama_model=ollama.model.currentText().strip(),
            openai_system_prompt=openai.prompt.toPlainText(),
            anthropic_system_prompt=anthropic.prompt.toPlainText(),
            gemini_system_prompt=gemini.prompt.toPlainText(),
            ollama_system_prompt=ollama.prompt.toPlainText(),
        )

    def _submit(self, commit: Callable[[ProgramSettings], None]) -> bool:
        try:
            draft = self._draft()
            commit(draft)
        except (ValueError, WorkbenchError) as exc:
            self.feedback.setText(str(exc))
            return False
        self._accepted = draft
        for page in self.pages.values():
            page.reset_credential_editor(draft)
        return True

    def apply(self) -> None:
        if self._submit(self._apply):
            self.feedback.setText("Applied for this run. Choose Save to use these settings on future launches.")

    def accept(self) -> None:
        if self._submit(self._save):
            super().accept()
