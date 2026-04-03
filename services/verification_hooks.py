"""
services/verification_hooks.py
───────────────────────────────
Runtime verification hooks for ATTICUS v5.0.0-beta.1.1.

Provides auditable diagnostic captures for live-provider verification
of the beta.1 multi-agent loop.  These hooks are instrumentation-only;
they do not change runtime behavior.

Usage during a live-provider run:
    from services.verification_hooks import capture_verification_snapshot

    snapshot = capture_verification_snapshot(
        store=store,
        session_id=sid,
        turn_result=result,
    )
    # snapshot is a dict suitable for logging or JSON export
"""
from __future__ import annotations

from typing import Any

from core.env_diagnostics import get_env_report
from core.logging_config import get_logger
from core.session_executor import SessionTurnResult
from core.types import APP_VERSION, SCHEMA_VERSION
from persistence.sqlite_store import SqliteStore

log = get_logger("verification_hooks")


def capture_verification_snapshot(
    *,
    store: SqliteStore,
    session_id: str,
    turn_result: SessionTurnResult | None = None,
    label: str = "verification",
) -> dict[str, Any]:
    """Capture a verification snapshot for audit.

    Returns a dict with runtime provenance, provider result metadata,
    session state, and cost attribution evidence — all the surfaces
    needed to verify the beta.1 loop with real providers.
    """
    env = get_env_report()
    snapshot: dict[str, Any] = {
        "label": label,
        "app_version": APP_VERSION,
        "schema_version": SCHEMA_VERSION,
        "python_executable": env.python_executable,
        "python_version": env.python_version.split()[0],
        "is_venv": env.is_venv,
        "venv_path": env.venv_path,
        "atticus_version": env.atticus_version,
    }

    # Provider turn result evidence
    if turn_result is not None:
        snapshot["turn"] = {
            "provider": turn_result.provider,
            "model_id": turn_result.model_id,
            "success": turn_result.success,
            "finish_reason": turn_result.finish_reason,
            "complete": turn_result.complete,
            "output_tokens": turn_result.output_tokens,
            "input_tokens": turn_result.input_tokens,
            "cancelled": turn_result.cancelled,
            "text_length": len(turn_result.text),
        }

    # Session cost/usage evidence
    session = store.get_session(session_id)
    if session is not None:
        snapshot["session"] = {
            "id": session.id,
            "name": session.name,
            "parent_session_id": session.parent_session_id,
            "total_cost_usd": session.total_cost_usd,
            "total_tokens": session.total_tokens,
            "total_input_tokens": session.total_input_tokens,
            "total_output_tokens": session.total_output_tokens,
        }

    # Memory cells linked to session
    cells = store.get_memory_cells(session_id)
    snapshot["stored_memory_cells"] = len(cells)

    # Audit trail count for session
    audit_records = store.audit.query(session_id=session_id, limit=1000)
    snapshot["audit_records"] = len(audit_records)

    log.info("Verification snapshot captured: %s  session=%s", label, session_id)
    return snapshot


def get_live_verification_checklist() -> list[str]:
    """Return the exact steps needed to verify the beta.1 loop with real providers.

    This is the checklist an operator follows when live-provider
    execution is available.
    """
    return [
        "1. Launch ATTICUS with valid API keys for at least one provider",
        "2. Open the Environment dialog and verify:",
        "   - Atticus version matches APP_VERSION from core/types.py",
        "   - Python executable and version match the running interpreter",
        "   - Virtual environment status is truthful (active or NOT ACTIVE)",
        "3. Start a Bridge Auto session with at least 3 turns",
        "4. Verify in the transcript that:",
        "   - No corrupted/garbled content appears",
        "   - Each turn shows complete text (no mid-sentence truncation without [incomplete:] marker)",
        "   - Token counts are non-zero and reasonable",
        "5. Check the live log for:",
        "   - finish_reason captured on each turn",
        "   - No 'corrupted chunk detected' warnings (clean provider path)",
        "6. Export transcript to Markdown and verify content integrity",
        "7. If max_spend_usd is set, verify budget enforcement pauses at threshold",
        "8. For the beta.1 spawn loop (requires LLM that can emit control signals):",
        "   - Verify a valid <atticus_control> signal is parsed",
        "   - Verify child worker spawns and appears in WorkerRegistry",
        "   - Verify child completion produces a StoredMemoryCell",
        "   - Verify distillation cost is attributed to the parent session",
        "   - Verify parent receives memory cell context on resume",
        "9. Capture a verification snapshot via services/verification_hooks.py",
    ]
