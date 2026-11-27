"""The health check a container runs for a process with no HTTP port (spec section 23).

Usage: `python -m apps.health.main --file … --max-age-s …`. It exits 0 when the process
touched its health file within the last `max-age-s` seconds, and 1 otherwise.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from core.process import HealthFile


class _Args(BaseModel):
    """The command line, parsed."""

    file: Path
    max_age_s: float


def main(argv: Sequence[str] | None = None) -> int:
    """Check the health file and return the exit code."""
    parser = argparse.ArgumentParser(description="Check that a process touched its health file.")
    parser.add_argument("--file", required=True)
    parser.add_argument("--max-age-s", required=True)
    args = _Args.model_validate(vars(parser.parse_args(argv)))
    return 0 if HealthFile(args.file).is_fresh(args.max_age_s) else 1


if __name__ == "__main__":
    sys.exit(main())
