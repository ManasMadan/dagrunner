"""The tickets table."""

from sqlalchemy.orm import Mapped, mapped_column

from helpdesk.models.helpdesk_base_model import HelpdeskBase


class TicketModel(HelpdeskBase):
    """One ticket. Times are ISO text, because SQLite's datetime type drops the UTC offset."""

    __tablename__ = "tickets"

    # SQLite makes an integer primary key the rowid, so it numbers tickets in the order they came.
    seq: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[str] = mapped_column(unique=True)
    customer: Mapped[str] = mapped_column(index=True)
    subject: Mapped[str]
    description: Mapped[str]
    status: Mapped[str]
    run_id: Mapped[str | None]
    created_at: Mapped[str]
    updated_at: Mapped[str]
