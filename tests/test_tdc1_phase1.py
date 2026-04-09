"""
tests/test_tdc1_phase1.py
─────────────────────────
TDC-1 Phase 1 acceptance tests:
  VERIFY-010 — Explicit logger coverage expansion
  DEBT-02 — Broad exception catch annotation inventory
"""
from __future__ import annotations

import re
from pathlib import Path

# ─────────────── VERIFY-010: Logger Coverage ─────────────────────────────────


# Modules that MUST have get_logger (have instrumentable logic)
_REQUIRED_LOGGER_MODULES = [
    "providers/base.py",
    "core/file_utils.py",
    "core/templating.py",
    "services/transcript_export.py",
    "persistence/path_migration.py",
]

# Modules that are pure type/protocol definitions (logger would be dead code)
_EXEMPT_MODULES = [
    "core/types.py",
    "core/session_executor.py",
    "core/errors.py",
    "core/events.py",
    "core/results.py",
    "core/work_chunk.py",
    "core/profiles.py",
]


class TestLoggerCoverage:
    """All modules with instrumentable logic must use get_logger."""

    def test_required_modules_have_logger(self) -> None:
        root = Path(__file__).resolve().parents[1]
        missing = []
        for mod_path in _REQUIRED_LOGGER_MODULES:
            src = (root / mod_path).read_text(encoding="utf-8")
            if "get_logger" not in src:
                missing.append(mod_path)
        assert not missing, f"Modules missing get_logger: {missing}"

    def test_exempt_modules_are_pure_definitions(self) -> None:
        """Exempt modules should not contain function bodies with side effects
        that would need logging (beyond class/dataclass definitions)."""
        root = Path(__file__).resolve().parents[1]
        for mod_path in _EXEMPT_MODULES:
            src = (root / mod_path).read_text(encoding="utf-8")
            # These should not have get_logger — verify exemption is still valid
            assert "get_logger" not in src, (
                f"{mod_path} has get_logger but is listed as exempt — "
                "review whether it still belongs in the exempt list"
            )

    def test_path_migration_uses_project_logger(self) -> None:
        """path_migration.py must use get_logger, not raw logging.getLogger."""
        from persistence.path_migration import log
        assert log.name == "workbench.path_migration"

    def test_base_provider_has_logger(self) -> None:
        from providers.base import log
        assert log.name == "workbench.base_provider"

    def test_templating_has_logger(self) -> None:
        from core.templating import log
        assert log.name == "workbench.templating"

    def test_file_utils_has_logger(self) -> None:
        from core.file_utils import log
        assert log.name == "workbench.file_utils"

    def test_transcript_export_has_logger(self) -> None:
        from services.transcript_export import log
        assert log.name == "workbench.transcript_export"


# ─────────────── DEBT-02: Catch Annotation Inventory ────────────────────────


class TestDebt02Annotations:
    """Non-SDK broad catches must have DEBT-02 boundary annotations."""

    def _count_annotated_catches(self, filepath: str) -> tuple[int, int]:
        """Return (total_broad_catches, annotated_catches) in a file."""
        root = Path(__file__).resolve().parents[1]
        src = (root / filepath).read_text(encoding="utf-8")
        total = len(re.findall(r"except Exception", src))
        annotated = len(re.findall(
            r"except Exception.*(?:DEBT-02|SDK boundary|must not crash|must never raise|"
            r"pragma: no cover|Tkinter clipboard|ctypes.*boundary|keyring SDK|"
            r"must remain broad|callback boundary|safety.net|handler boundary|"
            r"thread.death|TTS backend)",
            src,
        ))
        return total, annotated

    def test_session_catches_annotated(self) -> None:
        total, annotated = self._count_annotated_catches("core/session.py")
        assert total == annotated, (
            f"core/session.py has {total - annotated} unannotated broad catches"
        )

    def test_command_dispatch_catches_annotated(self) -> None:
        total, annotated = self._count_annotated_catches("services/command_dispatch.py")
        assert total == annotated, (
            f"services/command_dispatch.py has {total - annotated} unannotated broad catches"
        )

    def test_templating_catches_annotated(self) -> None:
        total, annotated = self._count_annotated_catches("core/templating.py")
        assert total == annotated, (
            f"core/templating.py has {total - annotated} unannotated broad catches"
        )

    def test_total_broad_catch_inventory(self) -> None:
        """The total count of broad catches should match the known inventory."""
        root = Path(__file__).resolve().parents[1]
        total = 0
        for py_file in root.rglob("*.py"):
            if any(p in py_file.parts for p in ("tests", "__pycache__", ".venv", "venv")):
                continue
            src = py_file.read_text(encoding="utf-8")
            total += len(re.findall(r"except Exception", src))
        # Current baseline is ~52 across project non-test Python files.
        # Range allows ±10 for normal development churn. If the count
        # changes significantly, review whether catches were added without
        # DEBT-02 annotations or removed without updating this range.
        assert 42 <= total <= 62, (
            f"Broad catch count {total} outside expected range [42, 62] — "
            "review whether catches were added or removed unexpectedly"
        )
