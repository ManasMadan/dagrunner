"""One entry of `GET /deliveries`."""

from external.dto.stored_delivery_dto import JsonObject
from external.schemas.delivery_answer import DeliveryAnswer


class DeliveryRecord(DeliveryAnswer):
    """A stored delivery, with the body it carried, as `GET /deliveries` lists it."""

    body: JsonObject
