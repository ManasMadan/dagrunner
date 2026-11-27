"""The error a route raises when its app was built with no platform to run on."""

from core.errors import BaseError


class PlatformNotAttached(BaseError):
    """The app was built only to describe itself, for the OpenAPI document; it serves nothing."""

    type = "platform_not_attached"

    def __init__(self) -> None:
        """Say why nothing can be served."""
        super().__init__("this app was built to export its document and has no platform")
