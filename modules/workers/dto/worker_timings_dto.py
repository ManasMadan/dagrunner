"""The timings a worker supervises a segment by."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WorkerTimings:
    """The timings a worker supervises a segment by, all in seconds.

    How often it heartbeats, how long heartbeats may fail before it gives the run up, how long
    a stopped child gets before it is killed, how often it looks at the child, and how long it
    waits for a killed child to be gone before giving up on it.
    """

    heartbeat_interval_s: float
    heartbeat_timeout_s: float
    cancel_grace_s: float
    poll_interval_s: float = 1.0
    kill_wait_s: float = 5.0
