"""Advisory locks against a real Postgres."""

import threading

import pytest

from modules.dispatch.protocols import DispatchUnitOfWorkFactory

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("commit", [True, False])
def test_two_transactions_take_one_advisory_lock_in_turn(
    uow_factory: DispatchUnitOfWorkFactory, *, commit: bool
) -> None:
    acquired = threading.Event()

    def second() -> None:
        with uow_factory() as uow:
            uow.locks.acquire(["wf"])
            acquired.set()

    thread = threading.Thread(target=second)
    with uow_factory() as first:
        first.locks.acquire(["wf", "wf:node", "wf"])
        thread.start()
        # The second transaction cannot get the lock while this one holds it.
        assert acquired.wait(0.5) is False
        if commit:
            first.commit()
    # Ending the first transaction, by commit or by rollback, lets the second one in.
    assert acquired.wait(5) is True
    thread.join()
