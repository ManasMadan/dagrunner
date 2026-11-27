"""The segment process refuses a command line it cannot run, before it touches anything."""

import pytest

from apps.segment.main import main


def test_a_command_line_without_a_run_id_is_refused() -> None:
    """argparse exits with its usage error code when a required argument is missing."""
    with pytest.raises(SystemExit) as exited:
        main(["--segment", "1", "--pool", "1c0.5m", "--report-file", "r.json"])
    assert exited.value.code == 2
