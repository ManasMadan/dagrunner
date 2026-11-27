"""Tests for the default error classifier."""

import copy
import pickle
from typing import Protocol

import httpx
import pytest
from pydantic import ValidationError

from core.errors import BaseError
from modules.retry import DefaultErrorClassifier, ErrorClassifier, PermanentError, RetryError
from modules.retry.constants.retry_constants import MESSAGE_LIMIT_BYTES, TRACEBACK_LIMIT_BYTES


class Loads(Protocol):
    """`pickle.loads`, typed as returning an object to narrow rather than Any."""

    def __call__(self, data: bytes, /) -> object:
        """Rebuild a value from its pickled bytes."""
        ...


UNPICKLE: Loads = pickle.loads


def validation_error() -> ValidationError:
    return ValidationError.from_exception_data("Ticket", [])


def http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "http://external.test/send")
    response = httpx.Response(status, request=request)
    return httpx.HTTPStatusError(f"status {status}", request=request, response=response)


def classifier() -> ErrorClassifier:
    return DefaultErrorClassifier()


def raise_boom(message: str) -> None:
    raise RuntimeError(message)


@pytest.mark.parametrize(
    ("exc", "permanent"),
    [
        (validation_error(), True),
        (MemoryError(), True),
        (http_error(400), True),
        (http_error(404), True),
        (http_error(499), True),
        (http_error(408), False),
        (http_error(429), False),
        (http_error(302), False),
        (http_error(500), False),
        (http_error(503), False),
        (TimeoutError(), False),
        (RuntimeError("boom"), False),
    ],
)
def test_classify(exc: BaseException, permanent: bool) -> None:
    info = classifier().classify(exc, node="send")
    assert (info.permanent, info.node, info.type) == (permanent, "send", type(exc).__name__)


def test_a_subclass_of_permanent_error_is_returned_as_itself() -> None:
    """A BaseError is not wrapped: the classifier hands back the same class, with its type."""

    class OutOfStock(PermanentError):
        """A workflow's own permanent error."""

        type = "out_of_stock"

    error = OutOfStock("gone")
    info = classifier().classify(error, node=None)
    assert isinstance(info, OutOfStock)
    assert info.permanent
    assert (info.type, info.message, info.node) == ("out_of_stock", "gone", None)
    assert info.traceback is not None
    assert info.traceback.endswith("OutOfStock: gone\n")
    assert error.traceback is None


def test_a_base_error_gets_the_node_and_traceback_it_lacks() -> None:
    """The missing node and traceback are filled in on a copy; the raised error is unchanged."""
    with pytest.raises(PermanentError) as caught:
        raise PermanentError("no")
    info = classifier().classify(caught.value, node="send")
    assert (info.type, info.permanent, info.node) == ("permanent_error", True, "send")
    assert info.traceback is not None
    assert "raise PermanentError" in info.traceback
    assert caught.value.node is None


def test_a_base_error_keeps_the_node_and_traceback_it_has() -> None:
    """An error that already names its node and traceback keeps them."""
    error = BaseError("boom", node="draft", traceback="tb")
    assert classifier().classify(error, node="send") == error


def test_a_base_error_with_a_permanent_cause_is_permanent() -> None:
    """A retryable BaseError raised `from` a permanent foreign error comes back permanent."""
    with pytest.raises(BaseError) as caught:
        raise BaseError("retry me") from http_error(404)
    info = classifier().classify(caught.value, node="send")
    assert (type(info), info.permanent, info.message, info.node) == (
        BaseError,
        True,
        "retry me",
        "send",
    )
    assert caught.value.permanent is False


class DoorStuck(RetryError):
    """A module's own retryable error whose constructor takes arguments of its own."""

    type = "door_stuck"

    def __init__(self, door: str, tries: int) -> None:
        self.door = door
        self.tries = tries
        super().__init__(f"the {door} door is stuck after {tries} tries")


def raise_door_stuck() -> None:
    """Raise a DoorStuck with no explicit cause."""
    raise DoorStuck("front", 1)


def raise_door_stuck_while_handling_a_permanent_error() -> None:
    """Raise a DoorStuck from inside the handler of a PermanentError, without `from` it."""
    try:
        raise PermanentError("no")
    except PermanentError:
        raise_door_stuck()


def test_a_module_error_raised_from_a_permanent_error_is_permanent_and_keeps_itself() -> None:
    """The class, its type and its own attributes survive; only the permanence changes."""
    with pytest.raises(DoorStuck) as caught:
        raise DoorStuck("front", 3) from PermanentError("the door is gone")
    info = classifier().classify(caught.value, node="open")
    assert isinstance(info, DoorStuck)
    assert (info.type, info.permanent, info.door, info.tries, info.node) == (
        "door_stuck",
        True,
        "front",
        3,
        "open",
    )
    assert caught.value.permanent is False


def test_a_base_error_with_a_retryable_cause_stays_retryable() -> None:
    """A cause that is not permanent leaves a retryable BaseError retryable."""
    with pytest.raises(DoorStuck) as caught:
        raise DoorStuck("front", 3) from TimeoutError()
    assert classifier().classify(caught.value, node="open").permanent is False


def test_a_base_error_raised_while_handling_a_permanent_one_is_retryable() -> None:
    """An implicit context is not a cause, for a BaseError as for any other exception."""
    with pytest.raises(DoorStuck) as caught:
        raise_door_stuck_while_handling_a_permanent_error()
    assert isinstance(caught.value.__context__, PermanentError)
    assert classifier().classify(caught.value, node="open").permanent is False


def test_a_permanent_base_error_stays_permanent_whatever_its_cause() -> None:
    """A BaseError that is permanent itself is not made retryable by a retryable cause."""
    with pytest.raises(PermanentError) as caught:
        raise PermanentError("no") from TimeoutError()
    assert classifier().classify(caught.value, node="send").permanent is True


@pytest.mark.parametrize(
    "error",
    [RetryError("boom"), PermanentError("no", node="send"), DoorStuck("front", 3)],
    ids=["retry-error", "permanent-error", "subclass-with-arguments"],
)
def test_the_retry_errors_pickle_and_copy(error: RetryError) -> None:
    """Each class keeps its type, fields and own attributes through a round trip."""
    for copied in [UNPICKLE(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)]:
        assert type(copied) is type(error)
        assert copied == error
        assert copied.__dict__ == error.__dict__


def test_the_retry_errors_have_their_types() -> None:
    """RetryError retries by default; PermanentError never does."""
    assert (RetryError("x").type, RetryError("x").permanent) == ("retry_error", False)
    assert (PermanentError("x").type, PermanentError("x").permanent) == ("permanent_error", True)


def test_a_long_base_error_message_keeps_its_last_2_kb() -> None:
    """The size limits apply to the platform's own errors too."""
    info = classifier().classify(BaseError("é" * MESSAGE_LIMIT_BYTES), node="send")
    assert MESSAGE_LIMIT_BYTES - 3 <= len(info.message.encode()) <= MESSAGE_LIMIT_BYTES


def test_the_traceback_names_the_frame_that_raised() -> None:
    with pytest.raises(RuntimeError) as caught:
        raise_boom("boom")
    info = classifier().classify(caught.value, node="send")
    assert info.message == "boom"
    assert info.traceback is not None
    assert "raise_boom" in info.traceback
    assert info.traceback.endswith("RuntimeError: boom\n")


def test_an_exception_that_was_never_raised_has_a_one_line_traceback() -> None:
    assert classifier().classify(RuntimeError("boom"), node="send").traceback == (
        "RuntimeError: boom\n"
    )


def test_a_long_traceback_keeps_its_last_8_kb() -> None:
    message = "é" * TRACEBACK_LIMIT_BYTES
    with pytest.raises(RuntimeError) as caught:
        raise_boom(message)
    info = classifier().classify(caught.value, node="send")
    assert info.traceback is not None
    # The cut may drop part of one multi-byte character, so allow a few bytes short.
    assert TRACEBACK_LIMIT_BYTES - 3 <= len(info.traceback.encode()) <= TRACEBACK_LIMIT_BYTES
    assert info.traceback.endswith(message[-100:] + "\n")


def test_a_long_message_keeps_its_last_2_kb() -> None:
    message = "start" + "é" * MESSAGE_LIMIT_BYTES + "end"
    info = classifier().classify(RuntimeError(message), node="send")
    assert MESSAGE_LIMIT_BYTES - 3 <= len(info.message.encode()) <= MESSAGE_LIMIT_BYTES
    assert info.message.endswith("éend")
    assert not info.message.startswith("start")


def test_lone_surrogates_are_escaped_rather_than_crashing() -> None:
    with pytest.raises(OSError, match="bad") as caught:
        raise OSError(2, "bad \udcff name")
    info = classifier().classify(caught.value, node="send")
    assert info.message == "[Errno 2] bad \\udcff name"
    assert info.traceback is not None
    assert info.traceback.endswith("FileNotFoundError: [Errno 2] bad \\udcff name\n")


def test_a_broken_str_gives_a_placeholder_message() -> None:
    class Unprintable(Exception):
        """An exception whose own __str__ fails."""

        def __str__(self) -> str:
            raise ValueError("cannot render")

    info = classifier().classify(Unprintable(), node="send")
    assert info.message == "<Unprintable: str() failed>"
    assert info.type == "Unprintable"


def wrap(cause: BaseException) -> RuntimeError:
    """Raise a RuntimeError whose explicit cause is `cause`, and return it."""
    with pytest.raises(RuntimeError) as caught:
        raise RuntimeError("wrapped") from cause
    return caught.value


@pytest.mark.parametrize(
    ("cause", "permanent"),
    [
        (PermanentError("no"), True),
        (http_error(404), True),
        (wrap(PermanentError("no")), True),
        (http_error(503), False),
        (TimeoutError(), False),
    ],
)
def test_the_explicit_cause_chain_is_followed(cause: BaseException, permanent: bool) -> None:
    info = classifier().classify(wrap(cause), node="send")
    assert (info.permanent, info.type) == (permanent, "RuntimeError")
    assert type(info) is BaseError


def raise_while_handling_a_permanent_error(*, suppress_context: bool) -> None:
    """Raise a RuntimeError from inside the handler of a PermanentError, without `from` it."""
    try:
        raise PermanentError("no")
    except PermanentError:
        if suppress_context:
            raise RuntimeError("while handling") from None
        raise_boom("while handling")


@pytest.mark.parametrize("suppress_context", [False, True])
def test_an_error_raised_while_handling_a_permanent_one_is_retryable(
    suppress_context: bool,
) -> None:
    with pytest.raises(RuntimeError) as caught:
        raise_while_handling_a_permanent_error(suppress_context=suppress_context)
    assert caught.value.__cause__ is None
    assert isinstance(caught.value.__context__, PermanentError)
    assert classifier().classify(caught.value, node="send").permanent is False


def test_an_exception_group_is_not_looked_inside() -> None:
    group = ExceptionGroup("several", [PermanentError("no")])
    assert classifier().classify(group, node="send").permanent is False


def test_a_cause_chain_that_loops_ends() -> None:
    first, second = RuntimeError("first"), RuntimeError("second")
    first.__cause__, second.__cause__ = second, first
    assert classifier().classify(first, node="send").permanent is False
