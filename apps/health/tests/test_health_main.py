"""The health check command the containers run."""

import os
import subprocess
import sys
import time
from pathlib import Path

from apps.health.main import main


def test_a_fresh_file_is_healthy(tmp_path: Path) -> None:
    """A file touched just now exits 0."""
    (tmp_path / "health").touch()
    assert main(["--file", str(tmp_path / "health"), "--max-age-s", "10"]) == 0


def test_a_stale_or_missing_file_is_unhealthy(tmp_path: Path) -> None:
    """A file older than the limit, or no file at all, exits 1."""
    health = tmp_path / "health"
    assert main(["--file", str(health), "--max-age-s", "10"]) == 1
    health.touch()
    old = time.time() - 60
    os.utime(health, (old, old))
    assert main(["--file", str(health), "--max-age-s", "10"]) == 1


def test_it_runs_as_a_module(tmp_path: Path) -> None:
    """`python -m apps.health.main` exits with the check's code."""
    (tmp_path / "health").touch()
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "apps.health.main",
            "--file",
            str(tmp_path / "health"),
            "--max-age-s",
            "10",
        ],
        check=False,
        timeout=30,
    )
    assert done.returncode == 0
