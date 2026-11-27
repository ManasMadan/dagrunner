"""The `retry` block of a settings file."""

from typing import Annotated

from pydantic import Field, PositiveInt

from modules.workflows.schemas.strict_schema import Seconds, Strict


class RetryFile(Strict):
    """Retry settings; a field left out is taken from the defaults."""

    max_attempts: PositiveInt | None = None
    initial_delay: Seconds | None = None
    backoff_factor: Annotated[float, Field(ge=1)] | None = None
    max_delay: Seconds | None = None
