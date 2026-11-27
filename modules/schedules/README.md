# modules/schedules

Cron, and the loop the scheduler process runs. The `schedules` table itself belongs to
`modules/workflows`, since registration rewrites it; this module is what fires it.

`FireSchedules` (`services/fire_schedules_service.py`) runs in one transaction. It locks the
entries whose `next_fire_at` has passed, skipping rows another scheduler holds. For each, unless
that entry still has an unfinished run, it makes a `queued` run on the workflow's latest
version through the `RunCreator`, with `trigger = cron`, the entry's tenant and input, and the
entry's name and fire time. Then it moves the entry to its first tick after now. After the
commit it admits each workflow that got a run. Two schedulers firing together still make one
run per tick, because the unique index on (workflow, entry, fire time) refuses the second
(`DuplicateScheduleTick`), which is passed over. A scheduler that was down for three ticks
makes one catch-up run, not three.

`SchedulerLoop` (`services/scheduler_loop.py`) runs each job when its interval has passed,
timed on a monotonic clock so a wall-clock change never shifts a job,
logs and passes over a job that raises, touches the health file and stops when the shutdown
flag is set. `SchedulesUnitOfWork` is `RunsUnitOfWork` plus `schedules`, and extends it because
firing hands its unit of work to the run creator.

| Name | What it is |
| --- | --- |
| `FireSchedules` | the cron operation, in `services/` |
| `CronJob` | the job that calls it every 5 s, in `services/` |
| `SchedulerLoop` | the loop, in `services/` |
| `Job`, `SchedulesUnitOfWork`, `SchedulesUnitOfWorkFactory` | protocols, in `protocols/` |
| `SchedulesError` | the base error, in `errors/` |

The other jobs sit beside the operations they call: `BackupAdmitDispatchJob` and
`RepublishJob` in `modules/dispatch`, `DueRetriesJob` in `modules/runs` and `DeadWorkerJob` in
`modules/workers`.

Extending it: a new scheduler job is a class with `name`, `interval_s` and `run()`, which
matches `Job` by shape without importing this module, and one line in
`apps/scheduler/main.py`.
