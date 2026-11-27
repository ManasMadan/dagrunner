"""The suppression scan as the formatter hook runs it on an edited file.

It runs the repo's scan (`scripts/check_suppressions.py`) on one file. `format_file`
calls it after ruff has finished, so the two never work on the file at the same time. A
`# type: ignore`, `# noqa`, coverage pragma, skipped test or `cast` is then sent back to
Claude to be fixed properly instead.
"""

import subprocess
import sys
from pathlib import Path

from hook_io import CHECK_SUPPRESSIONS


def scan(path: Path) -> str | None:
    """What the scan reports for one file, or None when it is clean or not Python."""
    if path.suffix != ".py" or not path.is_file():
        return None
    done = subprocess.run(
        [sys.executable, str(CHECK_SUPPRESSIONS), str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout if done.returncode else None
