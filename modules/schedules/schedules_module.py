"""Builds the schedules module's objects.

`FireSchedules`, `CronJob` and `SchedulerLoop` take only what the caller already holds (the
unit of work, the run creator, the clock, the `admit` call from `modules/dispatch`, the jobs),
so `apps/platform.py` builds `FireSchedules` and `apps/scheduler/main.py` the job and the loop.
"""
