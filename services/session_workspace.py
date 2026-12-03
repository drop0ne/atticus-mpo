"""Coordinate the selected conversation and its request settings without widgets."""
from __future__ import annotations

from dataclasses import replace

from core.trace_context import bind_trace
from core.types import SessionInfo
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.settings_controller import SettingsController
from services.transcript_manager import TranscriptManager
from services.viewmodel import WorkbenchViewModel


class SessionWorkspace:
    def __init__(self, store: SqliteStore, settings: SettingsController) -> None:
        self.store = store
        self.settings = settings
        self.conversation = ConversationService(store)
        self.transcript = TranscriptManager(self.conversation)
        self.view = WorkbenchViewModel(config=settings.settings)
        self._selected: SessionInfo | None = None
        self._drafts: dict[str, str] = {}

    def select(self, target: str, previous_draft: str) -> str:
        previous = self.conversation.session_id
        selected = self.store.get_session(target)
        if selected is None:
            raise ValueError("Session no longer exists.")
        with bind_trace(session_id=target, actor="operator"):
            turns = self.conversation.load_session(target)
        if previous:
            self._drafts[previous] = previous_draft
        self._selected = selected
        self.view.apply_config(self.settings.settings)
        self.view.on_session_loaded(selected, turns)
        return self._drafts.get(target, "")

    def refresh_settings(self) -> None:
        """Project accepted defaults onto the selected session's saved context."""
        cfg = self.settings.settings
        if self._selected is not None:
            cfg = replace(cfg, objective=self._selected.objective)
        self.view.apply_config(cfg)
        if self._selected is not None and self._selected.active_pack_id:
            self.view.apply_pack(self._selected.active_pack_id)
