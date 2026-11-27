"""The interfaces of the dispatch module."""

from modules.dispatch.protocols.dispatch_unit_of_work_protocol import (
    DispatchUnitOfWork,
    DispatchUnitOfWorkFactory,
)
from modules.dispatch.protocols.lock_repository_protocol import LockRepository
from modules.dispatch.protocols.router_protocol import Router

__all__ = ["DispatchUnitOfWork", "DispatchUnitOfWorkFactory", "LockRepository", "Router"]
