"""The database layer: the unit of work protocol and the errors.

The engine, the declarative base, the JSON codecs and `SqlUnitOfWork` are imported by their
file path, so importing this package loads no SQLAlchemy.
"""

from core.database.errors import DatabaseError
from core.database.protocols import UnitOfWork

__all__ = ["DatabaseError", "UnitOfWork"]
