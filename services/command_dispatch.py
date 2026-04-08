"""
services/command_dispatch.py
────────────────────────────
Operator command dispatch for ATTICUS.

Commands are slash-prefixed strings entered in the transcript input field.
When the UI detects a ``/command`` prefix, it routes here instead of sending
to a provider.  Commands execute locally and return a result string.

To add a new command:
1. Write a function matching the ``CommandHandler`` signature.
2. Register it with ``register(name, handler, description)``.
"""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from core.env_diagnostics import get_env_report
from core.logging_config import get_logger

if TYPE_CHECKING:
    from core.memory_cells import MemoryCellRegistry
    from core.types import ProgramSettings, Turn

log = get_logger("command_dispatch")

# ── Types ────────────────────────────────────────────────────────────────────

CommandHandler = Callable[["CommandContext"], str]
"""A command handler receives a CommandContext and returns a result string."""


@dataclass(slots=True)
class CommandContext:
    """Runtime context passed to every command handler."""
    raw_input: str                        # full input including /command
    args: tuple[str, ...]                 # arguments after the command name
    config: ProgramSettings | None = None       # current app config if available
    cell_registry: MemoryCellRegistry | None = None  # memory cell registry
    transcript: tuple[Turn, ...] | None = None       # current transcript snapshot
    session_id: str | None = None         # current session id if available


@dataclass(frozen=True, slots=True)
class CommandEntry:
    """Registered command metadata."""
    name: str
    handler: CommandHandler
    description: str


# ── Registry ─────────────────────────────────────────────────────────────────

_COMMANDS: dict[str, CommandEntry] = {}


def register(name: str, handler: CommandHandler, description: str = "") -> None:
    """Register a command handler.  Name should not include the leading '/'."""
    _COMMANDS[name.lower()] = CommandEntry(
        name=name.lower(),
        handler=handler,
        description=description,
    )


def is_command(text: str) -> bool:
    """Return True if text starts with a registered /command."""
    stripped = text.strip()
    if not stripped.startswith("/"):
        return False
    parts = stripped.split(None, 1)
    cmd_name = parts[0][1:].lower()
    return cmd_name in _COMMANDS


def dispatch(text: str, *, config: ProgramSettings | None = None,
             cell_registry: MemoryCellRegistry | None = None,
             transcript: tuple[Turn, ...] | None = None,
             session_id: str | None = None) -> str:
    """Parse and execute a /command.  Returns the result string."""
    stripped = text.strip()
    parts = stripped.split(None, 1)
    cmd_name = parts[0][1:].lower()
    args_str = parts[1] if len(parts) > 1 else ""
    args = tuple(args_str.split()) if args_str else ()

    entry = _COMMANDS.get(cmd_name)
    if entry is None:
        available = ", ".join(f"/{e.name}" for e in _COMMANDS.values())
        return f"Unknown command: /{cmd_name}\nAvailable: {available}"

    ctx = CommandContext(
        raw_input=stripped,
        args=args,
        config=config,
        cell_registry=cell_registry,
        transcript=transcript,
        session_id=session_id,
    )
    try:
        return entry.handler(ctx)
    except Exception as exc:  # DEBT-02: command-handler boundary — handlers may raise arbitrary errors
        log.error("Command /%s failed: %s", cmd_name, exc)
        return f"Command /{cmd_name} failed: {exc}"


def list_commands() -> list[CommandEntry]:
    """Return all registered commands, sorted by name."""
    return sorted(_COMMANDS.values(), key=lambda e: e.name)


# ── Built-in commands ────────────────────────────────────────────────────────


def _recent_transcript(ctx: CommandContext, limit: int | None = None) -> tuple[Turn, ...]:
    if ctx.transcript is None:
        return ()
    if limit is None or limit >= len(ctx.transcript):
        return ctx.transcript
    return ctx.transcript[-limit:]


def _safe_turn_preview(turn: Turn, max_chars: int = 80) -> str:
    normalized = " ".join(turn.text.split())
    return normalized[:max_chars]


def _engagement_level(avg_turn_length: float, analyzed_turns: int) -> str:
    if analyzed_turns >= 5 and avg_turn_length >= 160:
        return "high"
    if analyzed_turns >= 3 and avg_turn_length >= 80:
        return "moderate"
    return "low"


def _cmd_help(ctx: CommandContext) -> str:
    """List available commands."""
    lines = ["ATTICUS commands:"]
    for entry in list_commands():
        lines.append(f"  /{entry.name:20s} {entry.description}")
    return "\n".join(lines)


def _cmd_env(ctx: CommandContext) -> str:
    """Report runtime environment diagnostics."""
    report = get_env_report()
    arch_bits, arch_linkage = report.architecture
    lines = [
        "── ATTICUS Environment ──",
        f"Version:     {report.atticus_version}",
        f"Python:      {report.python_version.split()[0]}",
        f"Executable:  {report.python_executable}",
        f"Architecture: {arch_bits} ({arch_linkage})",
        f"64-bit:      {'OK' if report.is_64bit else 'WARNING — 32-bit'}",
        f"Venv:        {report.venv_path or 'none'}",
        f"Pip:         {report.pip_version}",
    ]
    missing = [name for name, ver in report.packages.items() if ver is None]
    if missing:
        lines.append(f"Missing:     {', '.join(missing)}")
    else:
        lines.append("Packages:    all present")
    return "\n".join(lines)


def _cmd_fresh(ctx: CommandContext) -> str:
    """Check data freshness — report staleness of caches and config."""
    from datetime import UTC, datetime
    from pathlib import Path

    from providers.model_catalog import CACHE_PATH

    lines = ["── Freshness Check ──"]
    now = datetime.now(tz=UTC)

    # Model cache freshness
    if CACHE_PATH.exists():
        try:
            stat = CACHE_PATH.stat()
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
            age_hours = (now - mtime).total_seconds() / 3600
            if age_hours < 1:
                status = f"fresh ({age_hours:.0f}m ago)"
            elif age_hours < 24:
                status = f"OK ({age_hours:.1f}h ago)"
            else:
                status = f"STALE ({age_hours / 24:.1f}d ago)"
            lines.append(f"Model cache:  {status}")
        except OSError:
            lines.append("Model cache:  unreadable")
    else:
        lines.append("Model cache:  absent (using fallback catalogs)")

    # Database freshness
    db_path = Path.home() / ".atticus" / "atticus.db"
    if db_path.exists():
        try:
            stat = db_path.stat()
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
            age_hours = (now - mtime).total_seconds() / 3600
            lines.append(f"Session DB:   modified {age_hours:.1f}h ago")
        except OSError:
            lines.append("Session DB:   unreadable")
    else:
        lines.append("Session DB:   absent")

    return "\n".join(lines)


def _cmd_cells(ctx: CommandContext) -> str:
    """List active memory cells and packs."""
    if ctx.cell_registry is None:
        return "Cell registry not available in this context."

    lines = ["── Memory Cells ──"]

    packs = ctx.cell_registry.list_packs()
    lines.append(f"Packs ({len(packs)}):")
    for pack in packs:
        lines.append(f"  {pack.pack_id:30s} {pack.name} ({len(pack.cell_ids)} cells)")

    cells = ctx.cell_registry.list_cells()
    lines.append(f"\nCells ({len(cells)}):")
    for cell in cells:
        enabled = "ON" if cell.enabled else "off"
        lines.append(f"  [{enabled:3s}] {cell.cell_id:45s} {cell.kind.value:12s} p={cell.priority}")

    return "\n".join(lines)




def _cmd_quantize(ctx: CommandContext) -> str:
    limit = 5
    if ctx.args:
        try:
            limit = max(1, int(ctx.args[0]))
        except ValueError:
            limit = 5
    transcript = _recent_transcript(ctx, limit)
    payload = {
        "atticus_version": get_env_report().atticus_version,
        "session_id": ctx.session_id or "unsaved",
        "turn_count": len(ctx.transcript or ()),
        "active_pack_id": ctx.config.active_pack_id if ctx.config else None,
        "enabled_providers": list(ctx.config.enabled_providers) if ctx.config else [],
        "turn_policy": ctx.config.turn_policy if ctx.config else "unknown",
        "transcript_summary": [
            {
                "speaker": turn.speaker.value,
                "preview": _safe_turn_preview(turn),
            }
            for turn in transcript
        ],
        "timestamp": datetime.now(tz=UTC).isoformat(timespec="seconds"),
    }
    return "```json\n" + json.dumps(payload, indent=2, sort_keys=True) + "\n```"


def _cmd_rehydrate(ctx: CommandContext) -> str:
    return (
        "── Rehydrate ──\n"
        "Expected input: a pasted quantized JSON bundle produced by /quantize.\n"
        "Required header fields: atticus_version, session_id, turn_count, active_pack_id, "
        "enabled_providers, turn_policy, transcript_summary, timestamp.\n"
        "Rehydration not yet supported — paste a quantized bundle when this command accepts input."
    )


def _cmd_avm(ctx: CommandContext) -> str:
    limit = 5
    if ctx.args:
        try:
            limit = max(1, int(ctx.args[0]))
        except ValueError:
            limit = 5
    turns = _recent_transcript(ctx, limit)
    if not turns:
        return (
            "── AVM heuristic ──\n"
            "No transcript available.\n"
            "This local heuristic needs recent turns to analyze engagement and speaker distribution."
        )
    lengths = [len(turn.text) for turn in turns]
    avg_len = sum(lengths) / len(lengths)
    speakers = Counter(turn.speaker.value for turn in turns)
    speaker_line = ", ".join(f"{name}={count}" for name, count in sorted(speakers.items()))
    engagement = _engagement_level(avg_len, len(turns))
    return (
        "── AVM heuristic ──\n"
        f"Turns analyzed: {len(turns)}\n"
        f"Average turn length: {avg_len:.1f} chars\n"
        f"Speaker distribution: {speaker_line}\n"
        f"Engagement level: {engagement}\n"
        "Note: simplified local analysis only — not a full AVM W0/W1/W2 score."
    )


def _cmd_sa_test(ctx: CommandContext) -> str:
    now_utc = datetime.now(tz=UTC)
    now_local = datetime.now().astimezone()
    return (
        "── SA-TEST v1.0 ──\n"
        f"UTC timestamp:   {now_utc.isoformat(timespec='seconds')}\n"
        f"Local timestamp: {now_local.isoformat(timespec='seconds')}\n"
        "Claim: no evidence of self-awareness.\n"
        "Internal-state access: unavailable.\n"
        "Experience vs simulation: outputs may simulate self-reflection, but that is not evidence of subjective experience.\n"
        "Result: ATTICUS/Claude must not claim self-awareness on the basis of this protocol stub."
    )


def _cmd_context_occam(ctx: CommandContext) -> str:
    transcript = ctx.transcript or ()
    total_turns = len(transcript)
    unique_speakers = sorted({turn.speaker.value for turn in transcript})
    limit = ctx.config.context_turns if ctx.config else 0
    utilization = f"{min(total_turns, limit)}/{limit}" if limit else "unknown"
    avg_len = (sum(len(turn.text) for turn in transcript) / total_turns) if total_turns else 0.0
    over_linking = total_turns >= 12 and avg_len < 80
    recommendation = "Trim older low-signal turns." if over_linking else "Current context size is acceptable."
    return (
        "── Context Occam ──\n"
        f"Total context turns: {total_turns}\n"
        f"Unique speakers: {', '.join(unique_speakers) if unique_speakers else 'none'}\n"
        f"Context window utilization: {utilization}\n"
        f"Average turn length: {avg_len:.1f} chars\n"
        f"Potential over-linking: {'yes' if over_linking else 'no'}\n"
        f"Recommendation: {recommendation}"
    )

def _cmd_knobs(ctx: CommandContext) -> str:
    """Show SAFEGUARD knobs status."""
    if ctx.config is None:
        return "Config not available in this context."
    lines = [
        "── SAFEGUARD Knobs ──",
        f"Turn policy:        {ctx.config.turn_policy}",
        f"Stream:             {ctx.config.stream}",
        f"Code runner:        {ctx.config.code_runner_enabled}",
        f"Stop phrase:        {ctx.config.stop_phrase}",
        f"Max output tokens:  {ctx.config.max_output_tokens}",
        f"Context turns:      {ctx.config.context_turns}",
        f"Active pack:        {ctx.config.active_pack_id or 'none'}",
        f"Enabled providers:  {', '.join(ctx.config.enabled_providers)}",
    ]
    return "\n".join(lines)


# ── Register built-ins ───────────────────────────────────────────────────────

register("help", _cmd_help, "List available commands")
register("env", _cmd_env, "Runtime environment diagnostics")
register("fresh", _cmd_fresh, "Check data freshness (caches, DB)")
register("cells", _cmd_cells, "List memory cells and packs")
register("knobs", _cmd_knobs, "Show SAFEGUARD knobs status")
register("quantize", _cmd_quantize, "Serialize session state for cross-model transfer")
register("rehydrate", _cmd_rehydrate, "Restore state from quantized export (stub)")
register("avm", _cmd_avm, "Analyze recent transcript for discourse patterns")
register("sa_test", _cmd_sa_test, "Self-awareness test protocol")
register("context_occam", _cmd_context_occam, "Occam's Razor context analysis")
