"""The contract child refuses a mode it does not know before it touches Postgres."""

import pytest

from modules.graph.tests.contract_child import main


def test_an_unknown_mode_is_refused_before_connecting() -> None:
    """A typo in a test's mode fails at once instead of hanging on a connection."""
    with pytest.raises(ValueError, match="unknown mode 'nap'"):
        main("postgresql://nowhere/none", "/nonexistent", "thread", "nap")
