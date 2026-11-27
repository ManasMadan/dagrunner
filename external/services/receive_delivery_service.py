"""Receiving one delivery, after whatever delay or failure the switches ask for."""

from collections.abc import Callable

from core.clock import Clock
from core.logging import setup_logger
from external.dto.stored_delivery_dto import JsonObject, StoredDelivery
from external.errors.failed_on_purpose_error import FailedOnPurpose
from external.protocols.deliveries_protocol import Deliveries
from external.protocols.fault_board_protocol import FaultSwitchboard

logger = setup_logger(__name__)


class ReceiveDelivery:
    """Stores a delivery once per key, unless the fault switches say otherwise."""

    def __init__(
        self,
        store: Deliveries,
        board: FaultSwitchboard,
        clock: Clock,
        sleep: Callable[[float], None],
    ) -> None:
        """Take the store, the switches, and the clock and sleep, so tests control time."""
        self._store = store
        self._board = board
        self._clock = clock
        self._sleep = sleep

    def execute(self, key: str, body: JsonObject) -> tuple[StoredDelivery, bool]:
        """Store the delivery and return it with True, or the first with this key and False.

        A delayed call waits first and is then handled, so a caller can time out while the
        delivery still lands. A call due to fail raises `FailedOnPurpose` and stores nothing,
        after its delay if it has one.
        """
        faults = self._board.take()
        if faults.delay_next:
            self._sleep(faults.delay_s)
        if faults.fail_next:
            logger.info("delivery_failed_on_purpose", key=key, status=faults.status)
            raise FailedOnPurpose(faults.status)
        delivery, created = self._store.save(key, body, self._clock.now(), dedupe=faults.dedupe)
        logger.info("delivery_received", key=key, created=created)
        return delivery, created
