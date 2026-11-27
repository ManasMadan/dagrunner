"""What created a run."""

from enum import StrEnum


class Trigger(StrEnum):
    """What created a run."""

    API = "api"
    CRON = "cron"
