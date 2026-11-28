"""The messages table."""

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from helpdesk.models.helpdesk_base_model import HelpdeskBase


class MessageModel(HelpdeskBase):
    """One message on a ticket's thread, in the order it was added."""

    __tablename__ = "messages"

    seq: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("tickets.id"), index=True)
    author: Mapped[str]
    name: Mapped[str]
    body: Mapped[str]
    at: Mapped[str]
    acknowledgement: Mapped[bool] = mapped_column(default=False)
