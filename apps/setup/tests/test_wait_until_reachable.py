"""Setup's wait for a store, on a fake clock: retried while refused, bounded in time."""

import pytest

from apps.setup.main import WAIT_INTERVAL_S, wait_until_reachable


class _Clock:
    """A monotonic clock that only moves when `sleep` is called."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now_s = 0.0
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        """Move the clock on by `seconds`."""
        self.slept.append(seconds)
        self.now_s += seconds

    def monotonic(self) -> float:
        """The time now."""
        return self.now_s


def refusing(times: int) -> list[str | None]:
    """The answers of a store that refuses `times` connections, then accepts one."""
    return [*(f"refused {n}" for n in range(1, times + 1)), None]


def test_a_store_that_refuses_at_first_is_retried_until_it_answers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Two refusals, then a connection: setup goes on, having logged each refused attempt."""
    clock, answers = _Clock(), refusing(2)
    assert wait_until_reachable(
        "rabbitmq", lambda: answers.pop(0), 60, clock.sleep, clock.monotonic
    )
    assert clock.slept == [WAIT_INTERVAL_S, WAIT_INTERVAL_S]
    out = capsys.readouterr().out
    assert (out.count("store_unreachable"), "refused 2" in out) == (2, True)


def test_a_store_that_never_answers_is_given_up_on_after_the_wait() -> None:
    """Refused every time: it tries until the wait is spent, then says the store is down."""
    clock = _Clock()
    assert not wait_until_reachable("postgres", lambda: "refused", 5, clock.sleep, clock.monotonic)
    assert 5 <= clock.now_s < 5 + WAIT_INTERVAL_S


def test_a_store_that_answers_at_once_is_not_waited_for() -> None:
    """No refusal, no sleep, even with no time to wait at all."""
    clock = _Clock()
    assert wait_until_reachable("postgres", lambda: None, 0, clock.sleep, clock.monotonic)
    assert clock.slept == []
