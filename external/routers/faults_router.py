"""The route that sets the fault switches."""

from fastapi import APIRouter

from external.protocols.fault_board_protocol import FaultSwitchboard
from external.schemas.fault_switches import FaultSwitches
from external.schemas.faults_answer import FaultsAnswer


def faults_router(board: FaultSwitchboard) -> APIRouter:
    """Build `POST /admin/faults` over the switches."""
    router = APIRouter()

    @router.post("/admin/faults")
    def set_faults(switches: FaultSwitches) -> FaultsAnswer:
        """Change the switches given and return them all."""
        faults = board.change(switches.over)
        return FaultsAnswer(
            fail_next=faults.fail_next,
            status=faults.status,
            delay_next=faults.delay_next,
            delay_s=faults.delay_s,
            dedupe=faults.dedupe,
        )

    return router
