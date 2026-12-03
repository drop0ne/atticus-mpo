"""ATTICUS desktop launcher for source checkouts and installed console scripts."""
from __future__ import annotations

import argparse
import logging
from pathlib import Path


def main() -> int:
    from core.types import APP_VERSION

    parser = argparse.ArgumentParser(description="ATTICUS Multi-Provider Orchestrator")
    parser.add_argument("--version", action="version", version=f"ATTICUS {APP_VERSION}")
    parser.add_argument("--qt", action="store_true", help="start the PySide6 session workbench")
    args = parser.parse_args()

    try:
        from core.logging_config import configure_logging, install_exception_bridges
        from persistence.path_migration import ensure_atticus_dir
    except ImportError:
        # Keep structural errors visible even in a partially extracted installation.
        logging.basicConfig(level=logging.INFO)
    else:
        # Opening app.log creates ~/.atticus. Give existing legacy data the first
        # chance to populate it on a first launch.
        ensure_atticus_dir()
        configure_logging()
        install_exception_bridges()

    from core.launch_guard import validate_launch_context

    # Console-script wrappers live under bin/ or Scripts/, outside the packages.
    validate_launch_context(Path(__file__).resolve().parent)
    if args.qt:
        try:
            from ui.qt_workbench import main as run_qt
        except ModuleNotFoundError as exc:
            if exc.name == "PySide6":
                parser.exit(2, 'Install the Qt workbench with: python -m pip install -e ".[qt]"\n')
            raise
        return run_qt()

    from ui.app import main as run_tk

    run_tk()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
