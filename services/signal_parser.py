"""
services/signal_parser.py
──────────────────────────
In-band control signal protocol and parser for ATTICUS v5.0.0-beta.1.

Defines a strict XML-based spawn protocol that LLM assistants can emit
as a complete turn to request child worker spawning.  The parser runs
at the turn-completion boundary *before* raw text is treated as a
normal assistant turn.

Protocol:
    <atticus_control version="1">
      <spawn_worker [provider="..."] [model_id="..."]
                    [temperature="..."] [max_spend_usd="..."]>
        objective text here
      </spawn_worker>
    </atticus_control>

Rules:
- Exact-match only: the entire turn text must be the control block
  (after stripping leading/trailing whitespace and markdown fences).
- Malformed, partial, or mixed natural-language text → treated as
  normal assistant output (returns None).
- At most one spawn signal per turn.
- LLMs often wrap XML in markdown fences; the parser strips these.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from core.logging_config import get_logger

log = get_logger("signal_parser")

# Pattern to strip markdown code fences around XML
_MARKDOWN_FENCE_RE = re.compile(
    r"^```(?:xml)?\s*\n?(.*?)\n?\s*```$",
    re.DOTALL | re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class SpawnWorkerSignal:
    """Parsed spawn-worker control signal."""

    objective: str
    provider: str | None = None
    model_id: str | None = None
    temperature: float | None = None
    max_spend_usd: float | None = None


def parse_spawn_signal(text: str) -> SpawnWorkerSignal | None:
    """Parse a spawn-worker control signal from assistant output.

    Returns a SpawnWorkerSignal if the text is a valid exact control
    block, or None if it is not (malformed, partial, or normal text).

    Gracefully strips markdown code fences before parsing.
    """
    raw = text.strip()
    if not raw:
        return None

    # Strip markdown code fences if present
    fence_match = _MARKDOWN_FENCE_RE.match(raw)
    if fence_match:
        raw = fence_match.group(1).strip()

    # Also handle inline fences without newlines
    raw = re.sub(r"^```xml\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"```\s*$", "", raw).strip()

    if not raw.startswith("<atticus_control"):
        return None

    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        log.debug("Control signal parse failed: malformed XML")
        return None

    if root.tag != "atticus_control":
        return None
    if root.attrib.get("version") != "1":
        log.debug("Control signal version mismatch: %s", root.attrib.get("version"))
        return None

    children = list(root)
    if len(children) != 1 or children[0].tag != "spawn_worker":
        return None

    node = children[0]
    objective = (node.text or "").strip()
    if not objective:
        log.debug("Control signal rejected: empty objective")
        return None

    def _maybe_float(name: str) -> float | None:
        value = node.attrib.get(name)
        if value is None or value == "":
            return None
        try:
            return float(value)
        except (ValueError, TypeError):
            log.debug("Control signal: invalid float for %s: %r", name, value)
            return None

    signal = SpawnWorkerSignal(
        objective=objective,
        provider=node.attrib.get("provider") or None,
        model_id=node.attrib.get("model_id") or None,
        temperature=_maybe_float("temperature"),
        max_spend_usd=_maybe_float("max_spend_usd"),
    )
    log.info("Parsed spawn signal: objective=%r provider=%s", objective[:60], signal.provider)
    return signal
