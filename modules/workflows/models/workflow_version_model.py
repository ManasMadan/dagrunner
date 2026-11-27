"""The `workflow_versions` table."""

from datetime import datetime

from sqlalchemy import Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.database.base_model import Base, Timestamp


class WorkflowVersionModel(Base):
    """One immutable snapshot of a workflow version.

    `settings` is typed `object` because what comes out of a JSONB column is unchecked;
    `snapshot_codec.py` parses it on the way out.
    """

    __tablename__ = "workflow_versions"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    settings: Mapped[object] = mapped_column(JSONB, nullable=False)
    graph_hash: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    loaded_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False)
