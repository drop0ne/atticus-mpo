"""Decide provider eligibility separately from storage and transcript visibility."""
from __future__ import annotations

import re
from collections.abc import Iterable

from core.types import Role, Speaker, Turn
from core.worker_delivery import text_hash

# Schema 9 predates source-bound exports. Legacy Tk and native labels can
# quarantine a row, but the text of a label can never authorize disclosure.
_WORKER_LABEL = re.compile(
    r"^\s*(?:\[(?:from\s+)?worker(?:\s|:|\])|worker\s+\S+\s*(?:·|\n\s*turn\s+\d+))",
    re.IGNORECASE,
)


def _eligible(turn: Turn) -> bool:
    if turn.worker_origin:
        # Only the owner and the verified receipt loader assign this runtime tag.
        return (turn.worker_origin == text_hash(turn.text) and turn.visibility == "user"
                and turn.speaker == Speaker.SYSTEM and turn.role == Role.SYSTEM)
    if turn.speaker == Speaker.SYSTEM or turn.role == Role.SYSTEM:
        return not _WORKER_LABEL.match(turn.text)
    return True


def eligible_history(history: Iterable[Turn]) -> tuple[Turn, ...]:
    """Keep unrelated context, including internal records and quoted user text."""
    return tuple(turn for turn in history if _eligible(turn))
