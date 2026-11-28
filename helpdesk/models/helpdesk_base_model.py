"""The declarative base of the helpdesk's own tables."""

from sqlalchemy.orm import DeclarativeBase


class HelpdeskBase(DeclarativeBase):
    """The base of the helpdesk's tables, which live in its SQLite file only, never in
    dagrunner's Postgres or its migrations."""
