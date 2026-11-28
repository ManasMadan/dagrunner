"""The route the workflow delivers acknowledgements and replies to."""

from typing import Annotated

from fastapi import APIRouter, Header

from core.clock import Clock
from core.logging import setup_logger
from helpdesk.protocols.tickets_protocol import Tickets
from helpdesk.schemas.delivery_answer import DeliveryAnswer
from helpdesk.schemas.delivery_body import DeliveryBody

logger = setup_logger(__name__)


def deliveries_router(store: Tickets, clock: Clock) -> APIRouter:
    """Build `POST /deliveries` over the store."""
    router = APIRouter()

    @router.post("/deliveries")
    def post_delivery(
        body: DeliveryBody, idempotency_key: Annotated[str, Header(min_length=1)]
    ) -> DeliveryAnswer:
        """Apply a delivery once per key; a repeat gets the first delivery and changes nothing.

        An unknown ticket is 404 and a reply the ticket's status does not permit is 409, through
        the app's error handlers.
        """
        delivery, duplicate = store.deliver(idempotency_key, body.request(), clock.now())
        logger.info(
            "delivery_applied", key=idempotency_key, ticket_id=body.ticket_id, duplicate=duplicate
        )
        return DeliveryAnswer(
            delivery_id=delivery.id,
            key=delivery.key,
            received_at=delivery.received_at,
            duplicate=duplicate,
        )

    return router
