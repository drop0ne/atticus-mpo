"""Owner-thread registry for operator-launched runs, independent of their views."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from services.worker_run import WorkerRun, WorkerSnapshot


class OperatorWorkerRegistry:
    def __init__(self) -> None:
        self._runs: dict[str, WorkerRun] = {}
        self._active: WorkerRun | None = None

    @property
    def active(self) -> WorkerRun | None:
        return self._active

    @contextmanager
    def launch(self, run: WorkerRun) -> Iterator[None]:
        """Reserve ownership before setup, then start only if the caller is ready."""
        run_id = run.worker.session_id
        if self._active is not None:
            raise ValueError("Another operator worker is active.")
        if run_id in self._runs:
            raise ValueError("This worker run is already registered.")
        self._runs[run_id] = self._active = run
        started = False
        try:
            yield
            # Setup and an earlier busy-slot refusal can both outlive a
            # settlement. Recheck on the owner thread, after the last callback.
            run.check_dispatch()
            run.worker.start()
            started = True
        finally:
            if not started:
                self._active = None
                del self._runs[run_id]
                run.abandon_launch()

    def poll(self) -> tuple[WorkerRun, WorkerSnapshot] | None:
        """Drain the active worker once; release its slot only after reconciliation."""
        run = self._active
        if run is None:
            return None
        run.poll()
        snapshot = run.snapshot()
        if snapshot.terminal:
            self._active = None
        return run, snapshot

    def forget(self, run: WorkerRun) -> None:
        """Retire a closed result without releasing a live or different owner."""
        if run is self._active:
            raise ValueError("An active worker must finish reconciliation before closing.")
        run_id = run.worker.session_id
        if self._runs.get(run_id) is run:
            del self._runs[run_id]
