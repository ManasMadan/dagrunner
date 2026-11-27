from datetime import timedelta

from core.clock import Clock, SystemClock


def test_system_clock_is_utc() -> None:
    clock: Clock = SystemClock()
    assert clock.now().utcoffset() == timedelta(0)
