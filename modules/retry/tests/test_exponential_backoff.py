"""Tests for the exponential backoff policy."""

from dataclasses import replace

import pytest

from core.errors import BaseError
from modules.retry import (
    ExponentialBackoff,
    InvalidAttempt,
    RetryDecision,
    RetryPolicy,
    RetrySettings,
)

RETRY = RetrySettings(max_attempts=10, initial_delay_s=1.0, backoff_factor=2.0, max_delay_s=60.0)
RETRYABLE = BaseError("", type="TimeoutError", node="send")
PERMANENT = BaseError("", type="permanent_error", permanent=True, node="send")


def backoff(rand: float) -> RetryPolicy:
    return ExponentialBackoff(rand=lambda: rand)


@pytest.mark.parametrize(
    ("attempt", "rand", "delay"), [(1, 1.0, 1.0), (2, 1.0, 2.0), (3, 0.0, 2.0), (7, 1.0, 60.0)]
)
def test_delay(attempt: int, rand: float, delay: float) -> None:
    assert backoff(rand).decide(RETRY, attempt, RETRYABLE) == RetryDecision(True, delay)


def test_the_last_attempt_before_the_limit_still_retries() -> None:
    assert backoff(1.0).decide(replace(RETRY, max_attempts=3), 2, RETRYABLE).retry is True


def unused_rand() -> float:
    raise AssertionError("no delay is drawn when there is no retry")


def test_no_retry_once_the_attempts_are_used_up() -> None:
    policy = ExponentialBackoff(rand=unused_rand)
    assert policy.decide(replace(RETRY, max_attempts=3), 3, RETRYABLE) == RetryDecision(False, 0.0)


def test_a_single_attempt_never_retries() -> None:
    policy = ExponentialBackoff(rand=unused_rand)
    assert policy.decide(replace(RETRY, max_attempts=1), 1, RETRYABLE) == RetryDecision(False, 0.0)


def test_no_retry_for_a_permanent_error() -> None:
    assert ExponentialBackoff(rand=unused_rand).decide(RETRY, 1, PERMANENT) == RetryDecision(
        False, 0.0
    )


def test_a_huge_attempt_past_the_limit_does_not_overflow() -> None:
    policy = ExponentialBackoff(rand=unused_rand)
    assert policy.decide(RETRY, 100_000, RETRYABLE) == RetryDecision(False, 0.0)


@pytest.mark.parametrize("attempt", [0, -1])
def test_an_attempt_below_one_is_a_caller_bug(attempt: int) -> None:
    """An attempt number below one is refused with a permanent InvalidAttempt."""
    with pytest.raises(InvalidAttempt, match="attempt counts from 1") as raised:
        backoff(1.0).decide(RETRY, attempt, RETRYABLE)
    assert raised.value.permanent
