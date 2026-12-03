"""Native draft editor for provider settings used during this application run."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.types import ProgramSettings, ProviderName, SecretStr
from providers.model_catalog import ModelCatalogService


class ProviderSettingsDialog(QDialog):
    def __init__(self, settings: ProgramSettings, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Provider settings")
        self.resize(610, 400)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Changes apply until you close the Qt workbench."))
        tabs = QTabWidget()
        layout.addWidget(tabs)
        catalog = ModelCatalogService()
        self.enabled: dict[ProviderName, QCheckBox] = {}
        self.models: dict[ProviderName, QComboBox] = {}
        self.credentials: dict[ProviderName, QLineEdit] = {}
        self.prompts: dict[ProviderName, QPlainTextEdit] = {}
        for provider in ProviderName:
            page = QWidget()
            form = QFormLayout(page)
            enabled = QCheckBox("Enable for manual turns")
            enabled.setChecked(provider.value in settings.enabled_providers)
            form.addRow(enabled)
            self.enabled[provider] = enabled

            model = QComboBox()
            model.setEditable(True)
            # Without credentials the catalog reads its cache or bundled defaults.
            model.addItems([option.model_id for option in catalog.get_models(provider).models])
            model.setCurrentText(settings.model_for(provider))
            form.addRow("Model ID", model)
            self.models[provider] = model

            connection = QLineEdit()
            if provider == ProviderName.OLLAMA:
                connection.setText(settings.ollama_endpoint)
                form.addRow("Ollama endpoint", connection)
            else:
                connection.setEchoMode(QLineEdit.EchoMode.Password)
                if settings.key_for(provider):
                    connection.setPlaceholderText("Key configured — leave blank to keep it")
                form.addRow("API key", connection)
            self.credentials[provider] = connection
            prompt = QPlainTextEdit()
            prompt.setPlainText(settings.system_prompt_for(provider))
            form.addRow("System prompt", prompt)
            self.prompts[provider] = prompt
            tabs.addTab(page, provider.value)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply_to(self, settings: ProgramSettings) -> ProgramSettings:
        def key(provider: ProviderName) -> SecretStr:
            entered = self.credentials[provider].text().strip()
            return SecretStr(entered) if entered else settings.key_for(provider)

        return replace(
            settings,
            enabled_providers=tuple(p.value for p in ProviderName if self.enabled[p].isChecked()),
            openai_key=key(ProviderName.OPENAI),
            anthropic_key=key(ProviderName.ANTHROPIC),
            gemini_key=key(ProviderName.GEMINI),
            ollama_endpoint=self.credentials[ProviderName.OLLAMA].text().strip(),
            openai_model=self.models[ProviderName.OPENAI].currentText().strip(),
            anthropic_model=self.models[ProviderName.ANTHROPIC].currentText().strip(),
            gemini_model=self.models[ProviderName.GEMINI].currentText().strip(),
            ollama_model=self.models[ProviderName.OLLAMA].currentText().strip(),
            openai_system_prompt=self.prompts[ProviderName.OPENAI].toPlainText(),
            anthropic_system_prompt=self.prompts[ProviderName.ANTHROPIC].toPlainText(),
            gemini_system_prompt=self.prompts[ProviderName.GEMINI].toPlainText(),
            ollama_system_prompt=self.prompts[ProviderName.OLLAMA].toPlainText(),
        )
