from unittest.mock import Mock

import pytest

from services.operator_worker_registry import OperatorWorkerRegistry
from services.worker_run import WorkerRun


def make_run(run_id):
    run = Mock(spec=WorkerRun)
    run.worker = Mock(session_id=run_id)
    run.snapshot.return_value.terminal = False
    return run


def test_single_owner_until_reconciliation_and_independent_retirement():
    registry = OperatorWorkerRegistry()
    first = make_run("first")
    second = make_run("second")
    with registry.launch(first):
        assert registry.active is first
        first.worker.start.assert_not_called()
    first.worker.start.assert_called_once_with()
    with pytest.raises(ValueError, match="active"), registry.launch(second):
        pytest.fail("Competing launch was admitted.")
    second.worker.start.assert_not_called()
    with pytest.raises(ValueError, match="reconciliation"):
        registry.forget(first)
    assert registry.poll() == (first, first.snapshot.return_value)
    assert registry.active is first
    first.snapshot.return_value.terminal = True
    assert registry.poll() == (first, first.snapshot.return_value)
    assert registry.active is None and registry.poll() is None
    assert first.poll.call_count == 2

    # The terminal result keeps its identity until its own view closes.
    foreign = make_run("first")
    registry.forget(foreign)
    with pytest.raises(ValueError, match="already registered"), registry.launch(foreign):
        pytest.fail("A terminal result was overwritten.")
    with registry.launch(second):
        registry.forget(first)
    assert registry.active is second
    second.snapshot.return_value.terminal = True
    registry.poll()
    with registry.launch(foreign):
        pass
    assert registry.active is foreign


@pytest.mark.parametrize("failure", ["setup", "start"])
def test_launch_failure_releases_identity_and_slot(failure):
    registry = OperatorWorkerRegistry()
    run = make_run("retry")
    if failure == "start":
        run.worker.start.side_effect = RuntimeError("startup failed")
    with pytest.raises(RuntimeError), registry.launch(run):
        if failure == "setup":
            raise RuntimeError("view failed")
    if failure == "setup":
        run.worker.start.assert_not_called()
    assert registry.active is None and registry.poll() is None
    retry = make_run("retry")
    with registry.launch(retry):
        pass
    retry.worker.start.assert_called_once_with()
