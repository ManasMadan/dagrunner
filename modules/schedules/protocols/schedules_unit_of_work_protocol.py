"""The unit of work the schedules module reads: the runs module's, plus the schedule entries."""

from collections.abc import Callable
from typing import Protocol

from modules.runs import RunsUnitOfWork
from modules.workflows import ScheduleRepository


class SchedulesUnitOfWork(RunsUnitOfWork, Protocol):
    """The runs module's unit of work with the schedule entries added.

    It extends `RunsUnitOfWork` because firing a schedule hands its unit of work to the
    `RunCreator`, inside the same transaction that moves the entry on.
    """

    @property
    def schedules(self) -> ScheduleRepository:
        """The schedule entries."""
        ...


type SchedulesUnitOfWorkFactory = Callable[[], SchedulesUnitOfWork]
