"""The routes that take and list deliveries."""

from typing import Annotated

from fastapi import APIRouter, Body, Header, HTTPException, Response, status

from external.dto.stored_delivery_dto import JsonObject
from external.errors.failed_on_purpose_error import FailedOnPurpose
from external.protocols.deliveries_protocol import Deliveries
from external.protocols.receive_delivery_protocol import DeliveryReceiver
from external.schemas.delivery_answer import DeliveryAnswer
from external.schemas.delivery_record import DeliveryRecord


def deliveries_router(receive: DeliveryReceiver, store: Deliveries) -> APIRouter:
    """Build `POST /deliveries` and `GET /deliveries` over the operation and the store."""
    router = APIRouter()

    @router.post("/deliveries", status_code=status.HTTP_201_CREATED)
    def post_delivery(
        body: Annotated[JsonObject, Body()],
        idempotency_key: Annotated[str, Header(min_length=1)],
        response: Response,
    ) -> DeliveryAnswer:
        """Store a delivery once per key; a repeat gets the first answer with 200."""
        try:
            delivery, created = receive.execute(idempotency_key, body)
        except FailedOnPurpose as error:
            raise HTTPException(error.status, error.message) from error
        if not created:
            response.status_code = status.HTTP_200_OK
        return DeliveryAnswer(
            delivery_id=delivery.id, key=delivery.key, received_at=delivery.received_at
        )

    @router.get("/deliveries")
    def list_deliveries() -> list[DeliveryRecord]:
        """List every delivery stored, in the order it arrived."""
        return [
            DeliveryRecord(
                delivery_id=delivery.id,
                key=delivery.key,
                received_at=delivery.received_at,
                body=delivery.body,
            )
            for delivery in store.all()
        ]

    return router
