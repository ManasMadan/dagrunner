import copy
import pickle
from typing import Protocol

import pytest

from core.errors import BaseError, InvalidEntity
from modules.runs import NodeFailed, RunsError


def error(node: str | None) -> BaseError:
    return BaseError("boom", type="RuntimeError", node=node)


@pytest.mark.parametrize(
    ("node", "error_node"), [("send", "send"), ("send", None), (None, "send"), (None, None)]
)
def test_node_failed_accepts_agreeing_or_missing_nodes(
    node: str | None, error_node: str | None
) -> None:
    assert NodeFailed(node, error(error_node)).node == node


def test_node_failed_refuses_an_error_from_another_node() -> None:
    with pytest.raises(InvalidEntity, match="'send' but its error names 'draft'"):
        NodeFailed("send", error("draft"))


class Loads(Protocol):
    """`pickle.loads`, typed as returning an object to narrow rather than Any."""

    def __call__(self, data: bytes, /) -> object:
        """Rebuild a value from its pickled bytes."""
        ...


UNPICKLE: Loads = pickle.loads


def test_runs_error_pickles_and_copies() -> None:
    """The module's base error survives a pickle, a copy and a deep copy."""
    error = RunsError("no such run", node="send")
    assert (error.type, error.permanent) == ("runs_error", False)
    for copied in [UNPICKLE(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)]:
        assert isinstance(copied, RunsError)
        assert copied == error
