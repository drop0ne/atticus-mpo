"""Run with python -B -W always tests/worker_tcl_probe.py SOURCE_ROOT on a display.

One process per tree. Finalizer IDs refer to Python wrappers, not the native
interpreter. Warning IDs identify the thread actually emitting each warning.
"""
from __future__ import annotations

import gc
import json
import sys
import threading
import time
import warnings
import weakref
from pathlib import Path


def trial(fixture, mode, number):
    root = fixture.tk.Tk()
    root.withdraw()
    session = fixture.WorkerSession(fixture._make_chunk(), fixture._make_profile())
    session.start()
    worker = session._thread
    window = fixture.WorkerWindow(root, session, fixture._make_chunk(), fixture._make_profile())
    row = {"mode": mode, "trial": number, "owner": threading.get_ident(), "worker": worker.ident}
    for widget, key in ((root, "root_gc"), (window, "window_gc")):
        weakref.finalize(widget, lambda k=key: row.update({k: threading.get_ident()}))
    # Construction already schedules polling. The status-label test polls again manually.
    if mode == "poll":
        time.sleep(0.05)
        window._poll_events()
    if mode in ("joined", "normal"):
        worker.join(3)
        if worker.is_alive():
            raise RuntimeError("Stub failed to terminate before terminal close")
    row.update(before=root.after_info(), live_before=worker.is_alive())
    row["cleanup"] = threading.get_ident()
    if mode == "normal":
        window._on_close()
    elif mode == "cancel":
        window._on_cancel_discard()
    else:
        window.destroy()
    row.update(after=root.after_info(), live_after=worker.is_alive())
    root.destroy()
    return row, worker


def main():
    tree = Path(sys.argv[1]).resolve(strict=True)
    sys.path.insert(0, str(tree))
    from tests import test_worker_window as fixture

    for name in ("tests.test_worker_window", "ui.worker_window", "core.session", "core.trace_context"):
        if not Path(sys.modules[name].__file__).resolve().is_relative_to(tree):
            raise RuntimeError(f"Wrong source tree for {name}")
    print(f"Tcl probe {tree.name} Python {sys.version.split()[0]} Tk {fixture.tk.TkVersion}", flush=True)
    emit = warnings.showwarning
    seen = []

    def report(message, category, filename, lineno, file=None, line=None):
        seen.append((threading.get_ident(), category.__name__, "Tcl interpreter" in str(message)))
        emit(message, category, filename, lineno, file, line)

    warnings.showwarning = report
    try:
        for mode in ("direct", "poll", "joined", "normal", "cancel"):
            start = len(seen)
            # Direct fixture destruction allows a stub to outlive its window.
            batch = [trial(fixture, mode, i) for i in range(1, 6)]
            for row, worker in batch:
                worker.join(3)
                row["terminated"] = not worker.is_alive()
                if not row["terminated"]:
                    raise RuntimeError("Stub failed to terminate")
            natural = len(seen)
            gc.collect()  # Drain remaining cycles on the owner thread between modes.
            for row, _ in batch:
                print(json.dumps(row))
            print(json.dumps({"mode": mode, "trials": len(batch), "warnings": seen[start:natural],
                              "owner_drain_warnings": seen[natural:]}), flush=True)
        print(f"Tcl probe total=25 warnings={len(seen)} tcl={sum(w[2] for w in seen)}")
    finally:
        warnings.showwarning = emit


if __name__ == "__main__":
    main()
