"""The declarative base of the service's own tables."""

from sqlalchemy.orm import DeclarativeBase


class ExternalBase(DeclarativeBase):
    """The base of the service's tables, apart from dagrunner's own.

    Its metadata lives in the service's SQLite file only, so nothing here can reach our Postgres
    or our migrations.
    """
