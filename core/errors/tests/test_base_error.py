"""Tests for BaseError, the base of every error in the repo."""

import copy
import pickle
from typing import Protocol

import pytest

from core.errors import BaseError, InvalidEntity


class OutOfStock(BaseError):
    """A subclass that sets its own defaults and carries one extra attribute."""

    type = "out_of_stock"
    permanent = True

    def __init__(self, sku: str) -> None:
        self.sku = sku
        super().__init__(f"{sku} is out of stock")


class DoorStuck(BaseError):
    """A subclass whose constructor takes two arguments of its own, neither of them a message."""

    type = "door_stuck"

    def __init__(self, door: str, tries: int) -> None:
        self.door = door
        self.tries = tries
        super().__init__(f"the {door} door is stuck after {tries} tries")


class Loads(Protocol):
    """`pickle.loads`, typed as returning an object to narrow rather than Any."""

    def __call__(self, data: bytes, /) -> object:
        """Rebuild a value from its pickled bytes."""
        ...


UNPICKLE: Loads = pickle.loads


def round_trips[E: BaseError](error: E) -> list[E]:
    """The error after a pickle, a shallow copy and a deep copy."""
    return [
        same_class(UNPICKLE(pickle.dumps(error)), error),
        copy.copy(error),
        copy.deepcopy(error),
    ]


def same_class[E: BaseError](value: object, error: E) -> E:
    """Narrow an unpickled value to the class of the error it was made from."""
    assert type(value) is type(error)
    assert isinstance(value, type(error))
    return value


def test_the_defaults_come_from_the_class() -> None:
    """With no overrides an error takes its type and permanence from its class."""
    error = BaseError("boom")
    assert (error.type, error.message, error.permanent, error.node, error.traceback) == (
        "error",
        "boom",
        False,
        None,
        None,
    )
    assert str(error) == "boom"


def test_type_and_permanent_fall_back_to_the_class() -> None:
    """A subclass's class attributes are its defaults, and keywords win over them."""
    error = OutOfStock("sku-1")
    assert (error.type, error.permanent, error.message) == (
        "out_of_stock",
        True,
        "sku-1 is out of stock",
    )
    other = BaseError("x", type="TimeoutError", permanent=True, node="send", traceback="tb")
    assert (other.type, other.permanent, other.node, other.traceback) == (
        "TimeoutError",
        True,
        "send",
        "tb",
    )
    assert (OutOfStock.type, BaseError.type, BaseError.permanent) == (
        "out_of_stock",
        "error",
        False,
    )


def test_errors_compare_by_their_five_fields_and_are_unhashable() -> None:
    """Values holding an error compare equal when the errors' fields do."""
    assert BaseError("boom", node="send") == BaseError("boom", node="send")
    assert BaseError("boom", node="send") != BaseError("boom", node="draft")
    assert BaseError("boom") != BaseError("boom", traceback="tb")
    assert BaseError("boom") != BaseError("boom", permanent=True)
    assert BaseError("boom") != BaseError("boom", type="other")
    assert BaseError("boom") != "boom"
    with pytest.raises(TypeError, match="unhashable"):
        hash(BaseError("boom"))


def test_extra_attributes_do_not_take_part_in_equality() -> None:
    """Two errors with the same five fields are equal even when their extras differ."""
    first, second = OutOfStock("sku-1"), OutOfStock("sku-1")
    second.sku = "sku-2"
    assert first == second


def test_with_node_returns_a_copy_that_keeps_the_class_and_its_attributes() -> None:
    """The copy is the same subclass with its extra attributes; the original is unchanged."""
    error = OutOfStock("sku-1")
    copied = error.with_node("send")
    assert isinstance(copied, OutOfStock)
    assert (copied.node, copied.sku, copied.message, copied.args) == (
        "send",
        "sku-1",
        "sku-1 is out of stock",
        error.args,
    )
    assert error.node is None


def test_replace_keeps_the_class_and_its_attributes_and_updates_args() -> None:
    """replace changes the copy's message, node and traceback, and its args with the message."""
    original = DoorStuck("front", 3)
    err = original.replace(message="still stuck", node="open", traceback=None)
    assert (type(err), err.args, str(err), err.node, err.tries, err.door) == (
        DoorStuck,
        ("still stuck",),
        "still stuck",
        "open",
        3,
        "front",
    )
    assert (original.message, original.node) == ("the front door is stuck after 3 tries", None)


def test_a_replaced_error_survives_a_pickle_with_its_new_message() -> None:
    """Because args follows the message, a pickled copy of a replaced error keeps the new one."""
    err = DoorStuck("front", 3).replace(message="still stuck", node="open", traceback="tb")
    for copied in round_trips(err):
        assert (copied, copied.args, copied.tries) == (err, ("still stuck",), 3)


def test_a_subclass_with_its_own_arguments_pickles_and_copies() -> None:
    """Pickle, copy and deepcopy rebuild a subclass without calling its constructor again."""
    err = DoorStuck("front", 3).with_node("open")
    for copied in round_trips(err):
        assert type(copied) is DoorStuck
        assert copied == err
        assert (copied.door, copied.tries, copied.args) == ("front", 3, err.args)


@pytest.mark.parametrize(
    "error",
    [
        BaseError("boom", type="TimeoutError", permanent=True, node="send", traceback="tb"),
        InvalidEntity("a finished run has no result", node="send"),
        OutOfStock("sku-1"),
    ],
    ids=["base", "invalid-entity", "out-of-stock"],
)
def test_every_error_class_pickles_and_copies(error: BaseError) -> None:
    """Each class keeps its type, fields and extra attributes through a round trip."""
    for copied in round_trips(error):
        assert type(copied) is type(error)
        assert copied == error
        assert (copied.args, copied.__dict__) == (error.args, error.__dict__)


def test_invalid_entity_has_its_own_type() -> None:
    """InvalidEntity is a BaseError with the type `invalid_entity`."""
    error = InvalidEntity("bad")
    assert (error.type, error.permanent, str(error)) == ("invalid_entity", False, "bad")
