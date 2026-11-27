"""The state machine route: the run machine as data (spec 9 and 17)."""

from fastapi import APIRouter

from core.types import JsonObject
from modules.runs.machines.run_machine import RUN_MACHINE


def state_machines_router() -> APIRouter:
    """Build `GET /state-machines`; it reads the machine the code runs on, and nothing else."""
    router = APIRouter(tags=["meta"])

    @router.get(
        "/state-machines",
        operation_id="get_state_machines",
        responses={200: {"content": {"application/json": {"example": RUN_MACHINE.describe()}}}},
    )
    def state_machines() -> JsonObject:
        """The run machine: its states, events, and where each event leads from and to."""
        return RUN_MACHINE.describe()

    return router
