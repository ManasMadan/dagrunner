"""Builds the workers module's objects.

The segment runner needs a checkpointer that `apps/segment/main.py` opens for the life of the
child, so that app builds it. The worker loop takes the consumer, the launcher, the timings and
the operations, all of which `apps/worker/main.py` already holds, so that app builds it from
its constructor. `ReapDeadWorkers` takes `CompleteSegment`, the clock and the timeout, which the
platform holds, so the platform builds it, and the scheduler app builds `DeadWorkerJob`.
"""
