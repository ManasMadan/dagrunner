"""Narrowing what the transitioner returns for a run the caller has locked.

The usual case, a moved run passed straight back, is covered by every operation that uses it.
"""

import pytest

from core.types import new_run_id
from modules.runs import RunMovedUnderLock
from modules.runs.services.fired_under_lock import fired_under_lock


def test_no_row_changed_under_a_lock_is_refused() -> None:
    """With the row locked no other writer can move it, so None is a bug, not a lost race."""
    run_id = new_run_id()
    with pytest.raises(RunMovedUnderLock) as err:
        fired_under_lock(None, run_id)
    assert (err.value.run_id, err.value.permanent) == (run_id, True)
