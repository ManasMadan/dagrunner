"""Read how many processes the kernel has killed for memory in this cgroup."""

from pathlib import Path


def read_oom_kills(path: Path) -> int:
    """Return the `oom_kill` count from a cgroup v2 `memory.events` file.

    A machine with no such file (a laptop, a cgroup v1 host) has no kills to report, so it
    reads 0, and so does a file with no `oom_kill` line.
    """
    try:
        text = path.read_text()
    except FileNotFoundError:
        return 0
    for line in text.splitlines():
        name, _, count = line.partition(" ")
        if name == "oom_kill":
            return int(count)
    return 0
