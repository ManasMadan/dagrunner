"""What `POST /deliveries` answers."""

from datetime import datetime

from pydantic import BaseModel


class DeliveryAnswer(BaseModel):
    """The delivery the key was first applied as, and whether this call was a repeat."""

    delivery_id: str
    key: str
    received_at: datetime
    duplicate: bool
