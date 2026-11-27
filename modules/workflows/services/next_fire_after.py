"""When a schedule entry fires next."""

from datetime import datetime

from croniter import croniter


def next_fire_after(cron: str, now: datetime) -> datetime:
    """Return the first tick of `cron` strictly after `now`, in the time zone of `now` (UTC)."""
    return next(croniter(cron, now, ret_type=datetime))
