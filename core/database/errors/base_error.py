"""The base of the errors the database layer raises."""

from core.errors import BaseError


class DatabaseError(BaseError):
    """The base of every error the database layer raises on purpose, so a caller can catch them
    as one. A repository that turns a database failure into its own error raises its module's
    error instead."""

    type = "database_error"
