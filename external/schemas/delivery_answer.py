"""What `POST /deliveries` answers."""

from datetime import datetime

from pydantic import BaseModel


class DeliveryAnswer(BaseModel):
    """What a caller gets back for a delivery, the same on every repeat of its key."""

    delivery_id: str
    key: str
    received_at: datetime
