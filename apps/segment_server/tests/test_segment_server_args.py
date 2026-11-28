"""The segment server refuses a command line it cannot use, before it serves anything."""

import pytest
from pydantic import ValidationError

from apps.segment_server.main import main


def test_pipe_ends_that_are_not_numbers_are_refused() -> None:
    """The two arguments are file descriptors, so anything but a number fails at once."""
    with pytest.raises(ValidationError):
        main(["requests", "responses"])
