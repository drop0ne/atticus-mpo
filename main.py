"""ATTICUS desktop entry point.

Run: python main.py

beta.1.4: Launch provenance guard runs before broad internal imports.
beta.2:   Durable logging configured BEFORE launch guard so bootstrap
          provenance logs reach the app.log file and live-log ring buffer.
"""
import sys

# Part 1 (beta.2): Configure durable logging FIRST.
# core.logging_config is stdlib-only, safe to import before broad internals.
# If this import fails, core/ itself is missing — the guard would also fail.
try:
    from core.logging_config import configure_logging, install_exception_bridges
    configure_logging()
    install_exception_bridges()
except ImportError:
    # Fractured tree — fall back to stderr so the guard's error message is visible
    import logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)-8s %(name)s: %(message)s",
        stream=sys.stderr,
    )

# Stage A + B: validate launch context.
# Now uses get_logger() so logs reach the durable sink.
from core.launch_guard import validate_launch_context

_app_root = validate_launch_context()

# Safe to import broad internals now
from ui.app import main  # noqa: E402

if __name__ == "__main__":
    main()
