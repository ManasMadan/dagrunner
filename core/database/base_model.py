"""The declarative base every model of ours sits on, with the naming convention they share."""

from enum import StrEnum

from sqlalchemy import DateTime, MetaData
from sqlalchemy.orm import DeclarativeBase

# Fixed names, so the migration, the models and the code that reads a constraint's name in an
# error all agree.
NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Timestamp = DateTime(timezone=True)


class Base(DeclarativeBase):
    """The declarative base, carrying the naming convention.

    Each model lives in the module that owns its table, so `Base.metadata` holds a table only
    once its model file has been imported. `migrations/env.py` imports every one.
    """

    metadata = MetaData(naming_convention=NAMING)


def one_of(column: str, values: type[StrEnum]) -> str:
    """Return SQL saying `column` holds one of an enum's values."""
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


def is_ours(name: str | None, type_: str, parent_names: object) -> bool:
    """Say whether Alembic should look at a schema object.

    LangGraph's checkpoint tables share the database but its own `setup()` manages them, so
    autogenerate and the drift test leave every table but ours alone.
    """
    return type_ != "table" or name in Base.metadata.tables
