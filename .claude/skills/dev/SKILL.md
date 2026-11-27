---
name: dev
description: Run the dagrunner stack locally, read its logs, and run one process by hand. Use when you need the services up, want to watch a run, or need to debug one process outside Compose.
---

# Run the stack

1. Start everything: `make up` (`docker compose up --build --detach --wait`). It
   returns once every service is healthy and `setup` has exited 0. Docker is the only
   prerequisite.
2. See what is running: `make ps`. Every service should be `healthy` or, for `setup`,
   `exited (0)`.
3. Follow the logs: `make logs`, or one service with `docker compose logs --follow
   <service>` (`api`, `scheduler`, `worker-1c0.5m`, `worker-2c2m`, `external`). Each
   line is JSON with `run_id`, `node` and `attempt` bound, so
   `docker compose logs api | grep <run_id>` follows one run.
4. Where things are: the API on http://localhost:8000 (its `/docs` page has an example
   for every endpoint), Grafana on http://localhost:3000, RabbitMQ's management UI on
   http://localhost:15672.
5. Run one process by hand against the stack's Postgres and RabbitMQ: stop its Compose
   service (`docker compose stop <service>`), then run its module with uv from the repo
   root, for example `uv run python -m apps.api.main` or `POOL=1c0.5m uv run python -m
   apps.worker.main`. Settings come from `.env`.
6. Run a whole graph with no broker or database: `uv run python -m managers.ticket_triage
   --input ticket.json --decision approve` prints the final state.
7. Stop the stack with `make down` (it asks first). Add `-v` by hand only when you mean to
   delete the data volumes.

## Done when

`make ps` shows every service healthy and `make doctor` reports `API ready: ok`.
