# core/process

What a long-running process (the scheduler, a worker) needs to stop cleanly and to show it is
alive. None of it knows what the process does.

- `ShutdownFlag`: set once when the process is asked to stop, read by its loop.
- `install_sigterm_handler(flag)`: makes SIGTERM set the flag instead of ending the process,
  so a worker can hand its run back before it goes.
- `HealthFile(path)`: `touch()` from the loop; `is_fresh(max_age_s)` says whether it was
  touched recently. `python -m apps.health.main --file … --max-age-s …` is the container's
  health check built on it.
- `StallWatchdog(health, stall_timeout_s, shutdown, exit)`: `start()` touches the file, then a
  daemon thread calls `exit(1)` (`os._exit` in a process) once the file is older than
  `stall_timeout_s`. Compose restarts a container when its process exits, not when its health
  check fails, so this is what brings a scheduler or worker stuck inside one call back. It
  stands down once a shutdown is asked for. A process frozen as a whole freezes the thread too.
