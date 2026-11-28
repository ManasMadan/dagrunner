"""Tests for the classifier that reads an LLM provider's HTTP status."""

import pytest

from core.errors import BaseError
from modules.retry import DefaultErrorClassifier, PermanentError, ProviderErrorClassifier
from modules.retry.retry_module import build_error_classifier


class ProviderError(Exception):
    """Stands in for an SDK's error: its own class, with the HTTP status as `status_code`."""

    def __init__(self, status_code: object) -> None:
        """Keep the status the provider answered with."""
        super().__init__(f"provider answered {status_code}")
        self.status_code = status_code


class APIConnectionError(Exception):
    """Stands in for an SDK's connection error, which carries no status."""


def raised_from(cause: BaseException) -> RuntimeError:
    """Return a RuntimeError raised `from` `cause`."""
    with pytest.raises(RuntimeError) as caught:
        raise RuntimeError("wrapped") from cause
    return caught.value


@pytest.mark.parametrize(
    ("exc", "permanent"),
    [
        (ProviderError(400), True),
        (ProviderError(401), True),
        (ProviderError(403), True),
        (ProviderError(404), True),
        (ProviderError(422), True),
        (raised_from(ProviderError(401)), True),
        (ProviderError(408), False),
        (ProviderError(409), False),
        (ProviderError(429), False),
        (ProviderError(500), False),
        (ProviderError(529), False),
        (ProviderError("401"), False),
        (ProviderError(True), False),
        (APIConnectionError("connection reset"), False),
        (TimeoutError(), False),
        (raised_from(ProviderError(503)), False),
    ],
)
def test_the_built_classifier_reads_a_provider_status(exc: BaseException, permanent: bool) -> None:
    """A refused request is permanent; a status that can pass, or none, retries."""
    info = build_error_classifier().classify(exc, node="classify")
    assert (info.permanent, info.node, info.type) == (permanent, "classify", type(exc).__name__)


def test_the_default_rules_still_hold() -> None:
    """The inner classifier's own permanent errors stay permanent."""
    classifier = ProviderErrorClassifier(DefaultErrorClassifier())
    assert classifier.classify(PermanentError("no"), node="send").permanent is True


class Passthrough:
    """An inner classifier that hands back the very error it was given, when it is a BaseError."""

    def classify(self, exc: BaseException, node: str | None) -> BaseError:
        """Return `exc` itself, or wrap anything else."""
        return exc if isinstance(exc, BaseError) else BaseError(str(exc), node=node)


def test_a_refusal_is_marked_on_a_copy() -> None:
    """The error the node raised is left as it was, whatever the inner classifier returns."""
    with pytest.raises(BaseError) as caught:
        raise BaseError("retry me") from ProviderError(401)
    info = ProviderErrorClassifier(Passthrough()).classify(caught.value, node="classify")
    assert (type(info), info.permanent, info.message) == (BaseError, True, "retry me")
    assert caught.value.permanent is False


def test_a_cause_chain_that_loops_ends() -> None:
    """A chain that comes back on itself is followed once."""
    first, second = ProviderError(503), ProviderError(502)
    first.__cause__, second.__cause__ = second, first
    assert build_error_classifier().classify(first, node="classify").permanent is False
