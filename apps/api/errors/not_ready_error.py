"""The error `readyz` raises when Postgres or RabbitMQ cannot be reached."""

from core.errors import BaseError


class NotReady(BaseError):
    """A service the API needs did not answer, so it should get no traffic for now."""

    type = "not_ready"
