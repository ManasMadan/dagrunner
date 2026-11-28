"""The deliveries table."""

from sqlalchemy.orm import Mapped, mapped_column

from helpdesk.models.helpdesk_base_model import HelpdeskBase


class TicketDeliveryModel(HelpdeskBase):
    """One delivery the helpdesk applied, keyed on the caller's idempotency key, so a repeat
    finds it and changes nothing."""

    __tablename__ = "deliveries"

    key: Mapped[str] = mapped_column(primary_key=True)
    id: Mapped[str] = mapped_column(unique=True)
    ticket_id: Mapped[str]
    kind: Mapped[str]
    received_at: Mapped[str]
