"""Turns an exception raised by a node into a BaseError.

It runs in the child process, where the exception object exists. It knows the httpx and
pydantic errors a node is likely to raise, neither of which the layering rule bans.
"""

import traceback
from collections.abc import Iterator

import httpx
from pydantic import ValidationError

from core.errors import BaseError
from core.logging import setup_logger
from modules.retry.constants.retry_constants import MESSAGE_LIMIT_BYTES, TRACEBACK_LIMIT_BYTES

logger = setup_logger(__name__)
# A client error that can pass: a request timeout, or too many requests for now. Every other
# 4xx says the request itself is wrong, so sending it again cannot help.
RETRYABLE_CLIENT_STATUSES = frozenset({408, 429})


class DefaultErrorClassifier:
    """Returns a BaseError as it is, and wraps any other exception in one.

    A `BaseError` comes back as its own class, on a copy that has the node and traceback
    filled in where they were missing. Any other exception becomes a `BaseError` whose `type`
    is its class name. Either way the result is permanent when the exception, or an explicit
    cause of it (`raise ... from`), is a permanent `BaseError` (such as `PermanentError`), a
    pydantic `ValidationError`, a `MemoryError`, or an HTTP 4xx other than 408 and 429;
    everything else retries. The message and traceback keep only their last
    `MESSAGE_LIMIT_BYTES` and `TRACEBACK_LIMIT_BYTES`.
    """

    def classify(self, exc: BaseException, node: str | None) -> BaseError:
        """Describe `exc`, raised in `node` (None when it rose outside any node)."""
        permanent = any(_is_permanent(link) for link in _causes(exc))
        if isinstance(exc, BaseError):
            classified = exc.replace(
                message=_tail(exc.message, MESSAGE_LIMIT_BYTES),
                node=node if exc.node is None else exc.node,
                traceback=_tail(exc.traceback or _traceback(exc), TRACEBACK_LIMIT_BYTES),
            )
            # `replace` keeps the class and its own arguments, which a constructor call could
            # not; a permanent cause then only has to set the flag on that fresh copy.
            classified.permanent = permanent
            return classified
        return BaseError(
            _tail(_message(exc), MESSAGE_LIMIT_BYTES),
            type=type(exc).__name__,
            permanent=permanent,
            node=node,
            traceback=_tail(_traceback(exc), TRACEBACK_LIMIT_BYTES),
        )


def _causes(exc: BaseException) -> Iterator[BaseException]:
    """Yield `exc` and its explicit causes, stopping if the chain loops back on itself.

    I follow only `__cause__`: `raise X from Y` states that Y is why X happened, while the
    implicit `__context__` only says what was being handled at the time.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__


def _is_permanent(exc: BaseException) -> bool:
    """Say whether this one exception, on its own, means trying again could not help."""
    if isinstance(exc, BaseError):
        return exc.permanent
    if isinstance(exc, ValidationError | MemoryError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return 400 <= status < 500 and status not in RETRYABLE_CLIENT_STATUSES
    return False


def _traceback(exc: BaseException) -> str:
    """Format `exc` with its traceback and its causes, the way Python prints it."""
    return "".join(traceback.format_exception(exc))


def _message(exc: BaseException) -> str:
    """Return `str(exc)`, or a placeholder when the exception's own `__str__` is broken."""
    try:
        return str(exc)
    except Exception:
        # A broken __str__ must not turn one failure into a crash of the code reporting it.
        logger.exception("exception_str_failed", exception_type=type(exc).__name__)
        return f"<{type(exc).__name__}: str() failed>"


def _tail(text: str, limit_bytes: int) -> str:
    """Keep the last `limit_bytes` bytes of `text` as UTF-8, where the most useful part is.

    Lone surrogates (from undecodable file names, say) cannot be encoded as they are, so they
    are written as backslash escapes. The cut can land inside a multi-byte character; dropping
    that fragment is harmless.
    """
    encoded = text.encode(errors="backslashreplace")
    return encoded[-limit_bytes:].decode(errors="ignore")
