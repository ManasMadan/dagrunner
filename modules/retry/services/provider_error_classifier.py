"""Reads the HTTP status an LLM provider's error carries, without knowing any provider's SDK."""

from collections.abc import Iterator

from core.errors import BaseError
from modules.retry.protocols.error_classifier_protocol import ErrorClassifier

# The statuses that say the request itself is wrong: bad input, a bad or missing key, no
# access, an unknown model, an input the provider refuses. Sending it again gets the same
# answer. Every other status (a timeout, a conflict, a rate limit, a server error) can pass.
PERMANENT_STATUSES = frozenset({400, 401, 403, 404, 422})


class ProviderErrorClassifier:
    """Makes a provider's refusal permanent, on top of another classifier.

    The Anthropic and OpenAI SDKs, among others, raise their own exception classes, which the
    inner classifier does not know, so it retries them. What they share is an integer
    `status_code` attribute, and that is all this reads: when the exception, or an explicit
    cause of it, carries one of `PERMANENT_STATUSES`, the inner classifier's result is made
    permanent. It never makes a result retryable, so every rule of the inner classifier holds,
    and an error with no status (a dropped connection, a timeout) keeps retrying.
    """

    def __init__(self, inner: ErrorClassifier) -> None:
        """Wrap the classifier whose result this one may make permanent."""
        self._inner = inner

    def classify(self, exc: BaseException, node: str | None) -> BaseError:
        """Describe `exc` with the inner classifier, then mark a provider refusal permanent."""
        classified = self._inner.classify(exc, node)
        if not any(_status(link) in PERMANENT_STATUSES for link in _causes(exc)):
            return classified
        # On a copy, since an inner classifier may hand back the very error the node raised.
        refused = classified.replace(
            message=classified.message, node=classified.node, traceback=classified.traceback
        )
        refused.permanent = True
        return refused


def _causes(exc: BaseException) -> Iterator[BaseException]:
    """Yield `exc` and its explicit (`raise ... from`) causes, once each."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__


def _status(exc: BaseException) -> int | None:
    """Return the integer `status_code` the exception carries, or None when it has none."""
    status: object = getattr(exc, "status_code", None)
    # bool is an int too, and no status is True or False.
    return status if isinstance(status, int) and not isinstance(status, bool) else None
