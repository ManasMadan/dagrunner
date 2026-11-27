"""The deliveries table."""

from sqlalchemy.orm import Mapped, mapped_column

from external.models.external_base_model import ExternalBase


class DeliveryModel(ExternalBase):
    """One stored delivery.

    The key is indexed but not unique, because with dedupe off the service must store every
    repeat. The body and the time are text: SQLite's datetime type drops the UTC offset, and the
    body is parsed back into JSON when it is read.
    """

    __tablename__ = "deliveries"

    # SQLite makes an integer primary key the rowid, so this is the order deliveries arrived in.
    seq: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[str] = mapped_column(unique=True)
    key: Mapped[str] = mapped_column(index=True)
    body: Mapped[str]
    received_at: Mapped[str]
