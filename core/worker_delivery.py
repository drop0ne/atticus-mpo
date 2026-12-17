"""Canonical Worker source commitments and exact, bounded parent deliveries."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from core.errors import PersistenceError
from core.results import MissionResult


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, weakref_slot=True)
class WorkerIdentity:
    parent_id: str
    run_id: str
    chunk_id: str
    provider: str
    model_id: str
    objective: str = field(repr=False)

    def commitment(self, response: str | None) -> dict[str, object]:
        # Staging remains in memory. The usage ledger never holds private prose.
        return {
            "chunk_id": self.chunk_id,
            "objective_sha256": text_hash(self.objective),
            "source_sha256": text_hash(response) if response is not None else None,
        }


@dataclass(frozen=True, slots=True)
class WorkerDelivery:
    """Reconstruct the payload at the write boundary from finalized sources."""

    owner: WorkerIdentity
    sources: tuple[str, ...] = field(repr=False)
    number: int | None = None
    selection: tuple[int, int] | None = None
    result: MissionResult | None = field(default=None, repr=False)

    @property
    def internal(self) -> bool:
        return self.number is None

    def render(self) -> tuple[str, str]:
        """Return the one receipt key and exact text authorized by this proof."""
        who = self.owner
        if not self.sources or any(not isinstance(t, str) or not t.strip() for t in self.sources):
            raise PersistenceError("Missing finalized Worker content.")
        if self.number is None:
            result = self.result
            if (self.selection is not None or result is None or not result.success or result.discarded
                    or result.errors or result.final_state != "COMPLETED"
                    or (result.session_id, result.chunk_id, result.goal) != (who.run_id, who.chunk_id, who.objective)
                    or type(result.metrics.get("turns_completed")) is not int
                    or result.metrics.get("turns_completed") != len(self.sources)
                    or result.metrics.get("provider") != who.provider or result.metrics.get("model_id") != who.model_id
                    or result.metrics.get("worker_sources") != tuple(map(text_hash, self.sources))):
                raise PersistenceError("Worker completion does not match the terminal result.")
            label = f"Worker {who.run_id} · {who.provider}/{who.model_id}"
            body = "\n\n".join(f"Turn {i}\n{text}" for i, text in enumerate(self.sources, 1))
            return "completion", f"{label}\nObjective: {who.objective}\n\n{body}"

        if type(self.number) is not int or self.number < 1 or len(self.sources) != 1 or self.result is not None:
            raise PersistenceError("Select a single finalized Worker response.")
        text = self.sources[0]
        key = f"response-{self.number}"
        heading = f"Worker {who.run_id}\n\nTurn {self.number}"
        if self.selection is not None:
            start, end = self.selection
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
                raise ValueError("Select a valid range within the finalized response.")
            if (start, end) != (0, len(text)):
                text = text[start:end]
                if not text.strip():
                    raise ValueError("Select nonblank finalized text.")
                key += f":range:{start}:{end}"
                heading += f" (excerpt, characters {start + 1} to {end})"
        return key, f"{heading}\n{text}"

    def verify(self, receipts: list[dict[str, object]]) -> None:
        """Require the exact ordered sequence for merges and the exact source for excerpts."""
        if self.internal and len(receipts) != len(self.sources):
            raise PersistenceError("Incomplete Worker receipt sequence.")
        for number, text in enumerate(self.sources, self.number or 1):
            if number > len(receipts):
                raise PersistenceError("Missing finalized Worker turn.")
            row = receipts[number - 1]
            expected = {
                **self.owner.commitment(text), "run_id": self.owner.run_id, "turn_number": number,
                "provider": self.owner.provider, "model_id": self.owner.model_id,
            }
            if (row.get("complete") is not True or type(row.get("turn_number")) is not int
                    or any(row.get(k) != v for k, v in expected.items())):
                raise PersistenceError("Conflicting or incomplete Worker source evidence.")
