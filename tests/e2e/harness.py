"""The stack the end-to-end tests drive: every process of the platform, run as a subprocess.

`Stack` runs setup, the API, the scheduler and the simulated external service against one
database and one vhost of the session's Postgres and RabbitMQ containers, and starts workers
when a test asks for them. Each process writes its log lines to its own file, which is how a
test reads what happened inside a worker and its segment children.

The workflows are registered from a copy of `workflows/` with every schedule taken out. The
video workflow's `nightly` entry could otherwise fire during a test and take the single
`transcode` slot from the run a test is watching. Cron firing once per tick is
covered by the scheduler's own tests and by demo 10.

`restart_all` restarts the platform's processes, not Postgres or RabbitMQ: the containers
belong to the session. Restarting everything, the stores included, is what the Compose demo
does.
"""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx
import yaml
from pydantic import TypeAdapter, ValidationError

from external.schemas.delivery_record import DeliveryRecord
from modules.runs.schemas.run_accepted import RunAccepted
from modules.runs.schemas.run_detail import RunDetail
from modules.runs.schemas.run_page import RunPage
from tests.support.serving import free_port, wait_until_healthy

ROOT = Path(__file__).resolve().parents[2]
POLL_S = 0.1
STOP_S = 20.0
SETUP_S = 120.0
FINISHED = frozenset({"succeeded", "failed", "rejected", "cancelled"})
LOG_LINE = TypeAdapter(dict[str, object])
YAML_OBJECT = TypeAdapter(dict[str, object])
DELIVERIES = TypeAdapter(list[DeliveryRecord])

type Pool = Literal["1c0.5m", "2c2m"]


@dataclass(frozen=True, slots=True)
class Proc:
    """One process the stack started: its name, the process itself and the file it logs to."""

    name: str
    popen: subprocess.Popen[bytes]
    log: Path
    env: Mapping[str, str]

    def alive(self) -> bool:
        """Say whether the process is still running."""
        return self.popen.poll() is None


def copy_workflows(source: Path, target: Path) -> Path:
    """Copy the workflow files to `target` with every schedule taken out."""
    for path in source.rglob("*.yaml"):
        data = YAML_OBJECT.validate_python(yaml.safe_load(path.read_text()))
        relative = path.relative_to(source)
        data.pop("schedules", None)
        (target / relative).parent.mkdir(parents=True, exist_ok=True)
        # JSON is YAML too, and needs no typed dumper.
        (target / relative).write_text(json.dumps(data))
    return target


class Stack:
    """The platform's processes on one database and vhost, and the calls a test makes on them."""

    def __init__(self, workdir: Path, database_url: str, rabbitmq_url: str) -> None:
        """Lay out the folders and the environment every process shares; start nothing yet."""
        self._workdir = workdir
        self._logs = workdir / "logs"
        self._logs.mkdir()
        self.workflows = copy_workflows(ROOT / "workflows", workdir / "workflows")
        api_port = free_port()
        external_port = free_port()
        external_url = f"http://127.0.0.1:{external_port}"
        self._api_port = api_port
        # The processes run in `workdir`, where there is no `.env`, so a developer's file in the
        # repo root cannot change what the tests run; the repo reaches them on PYTHONPATH.
        self._env = os.environ | {
            "PYTHONPATH": str(ROOT),
            "DATABASE_URL": database_url,
            "RABBITMQ_URL": rabbitmq_url,
            "WORKFLOWS_DIR": str(self.workflows),
            "MANAGERS_PACKAGE": "managers",
            "LLM_MODE": "mock",
            "MOCK_LLM_DELAY_S": "0",
            "FAULTS": "",
            "HEALTH_FILE": "",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "",
            "LOG_LEVEL": "INFO",
            "HEARTBEAT_INTERVAL_S": "0.5",
            "HEARTBEAT_TIMEOUT_S": "3",
            "CANCEL_GRACE_S": "1",
            "EXTERNAL_DB_PATH": str(workdir / "external.sqlite3"),
            "EXTERNAL_HOST": "127.0.0.1",
            "EXTERNAL_PORT": str(external_port),
            "EXTERNAL_URL": external_url,
            "PYTHONUNBUFFERED": "1",
        }
        self.api = httpx.Client(base_url=f"http://127.0.0.1:{api_port}", timeout=10)
        self.external = httpx.Client(base_url=external_url, timeout=10)
        self._services: list[Proc] = []
        self._workers: dict[str, Proc] = {}
        self._started = 0

    def start(self) -> None:
        """Run setup, then start the external service, the API and the scheduler."""
        self.rerun_setup(None)
        self._start_services()

    def _start_services(self) -> None:
        """Start the long-running services and wait until the two HTTP ones answer."""
        self._services = [
            self._spawn("external", ["-m", "external"], {}),
            self._spawn(
                "api",
                ["-m", "apps.api.main", "--host", "127.0.0.1", "--port", str(self._api_port)],
                {},
            ),
            self._spawn("scheduler", ["-m", "apps.scheduler.main"], {}),
        ]
        wait_until_healthy(str(self.external.base_url.join("/healthz")))
        wait_until_healthy(str(self.api.base_url.join("/readyz")))

    def rerun_setup(self, also: Path | None) -> None:
        """Run `python -m apps.setup.main`, with `--also` when given, and fail unless it exits 0."""
        args = ["-m", "apps.setup.main", *([] if also is None else ["--also", str(also)])]
        log = self._next_log("setup")
        with log.open("ab") as out:
            done = subprocess.run(
                [sys.executable, *args],
                cwd=self._workdir,
                env=self._env,
                stdout=out,
                stderr=subprocess.STDOUT,
                timeout=SETUP_S,
                check=False,
            )
        assert done.returncode == 0, f"setup exited {done.returncode}:\n{log.read_text()}"

    def start_worker(self, pool: Pool, **env: str) -> Proc:
        """Start a worker for `pool`; `env` adds settings such as `FAULTS` for it alone."""
        name = f"worker-{pool}-{self._started + 1}"
        worker = self._spawn(name, ["-m", "apps.worker.main"], {"POOL": pool, **env})
        self._workers[name] = worker
        return worker

    def worker_holding(self, run_id: str) -> Proc:
        """The worker the API names as holding the run."""
        worker_id = self.run(run_id).worker_id
        assert worker_id in self._workers, f"run {run_id} is held by {worker_id!r}"
        return self._workers[worker_id]

    def kill(self, proc: Proc) -> None:
        """SIGKILL a worker and its segment children, as a container kill would."""
        self._workers.pop(proc.name, None)
        _kill_tree(proc)

    def stop_workers(self) -> None:
        """Stop every worker with SIGTERM, as a deploy would."""
        _stop(list(self._workers.values()))
        self._workers.clear()

    def restart_all(self) -> None:
        """Stop every process with SIGTERM and start them again on the same ports, with the
        same workers, as `docker compose restart` does."""
        workers = list(self._workers.values())
        _stop([*workers, *self._services])
        self._workers.clear()
        self._start_services()
        for worker in workers:
            pool = worker.env["POOL"]
            assert pool in ("1c0.5m", "2c2m")
            self.start_worker(pool, **dict(worker.env))

    def close(self) -> None:
        """Stop everything and close the clients."""
        _stop([*self._workers.values(), *self._services])
        self.api.close()
        self.external.close()

    def submit(self, body: Mapping[str, object], key: str | None = None) -> RunAccepted:
        """Submit a run and return what the API accepted; fails unless it answers 202."""
        headers = {} if key is None else {"Idempotency-Key": key}
        response = self.api.post("/runs", json=body, headers=headers)
        assert response.status_code == 202, response.text
        return RunAccepted.model_validate_json(response.content)

    def run(self, run_id: str) -> RunDetail:
        """Read the run from the API."""
        response = self.api.get(f"/runs/{run_id}")
        assert response.status_code == 200, response.text
        return RunDetail.model_validate_json(response.content)

    def wait_until(
        self, run_id: str, check: Callable[[RunDetail], bool], what: str, timeout_s: float = 30
    ) -> RunDetail:
        """Poll the run until `check` holds, failing with the run and the logs at the deadline,
        or at once if a service or a worker the test did not kill has died."""
        deadline = time.monotonic() + timeout_s
        while True:
            run = self.run(run_id)
            if check(run):
                return run
            procs = [*self._services, *self._workers.values()]
            dead = [proc.name for proc in procs if not proc.alive()]
            assert not dead, f"{dead} exited while waiting for {what}\n{self._tails()}"
            if time.monotonic() > deadline:
                raise AssertionError(
                    f"run {run_id} never reached {what} in {timeout_s} s; it is {run.state}\n"
                    f"{run.model_dump_json(indent=1)}\n{self._tails()}"
                )
            time.sleep(POLL_S)

    def wait_for(self, run_id: str, state: str, timeout_s: float = 30) -> RunDetail:
        """Wait until the run is in `state`; a different finished state fails at once."""

        def reached(run: RunDetail) -> bool:
            """Say whether the run is there, and stop on a finish that is not the one awaited."""
            assert run.state == state or run.state not in FINISHED, (
                f"run {run_id} ended {run.state}, not {state}\n{run.model_dump_json(indent=1)}"
            )
            return run.state == state

        return self.wait_until(run_id, reached, state, timeout_s)

    def cancel_unfinished(self, tenant: str) -> None:
        """Cancel every unfinished run of the tenant and wait until each has finished, so a
        test that failed half way leaves nothing to hold a slot or a worker for the next."""
        response = self.api.get("/runs", params={"tenant_id": tenant, "limit": 200})
        assert response.status_code == 200, response.text
        left = [str(run.run_id) for run in RunPage.model_validate_json(response.content).items]
        for run_id in left:
            if self.run(run_id).state not in FINISHED:
                # A run that finished in between answers 409; either way it ends finished.
                self.api.post(f"/runs/{run_id}/cancel")
        for run_id in left:
            self.wait_until(run_id, lambda run: run.state in FINISHED, "a finished state")

    def deliveries(self, run_id: str) -> list[DeliveryRecord]:
        """The deliveries the external service holds for this run's send."""
        response = self.external.get("/deliveries")
        assert response.status_code == 200, response.text
        key = f"{run_id}:send"
        return [
            delivery
            for delivery in DELIVERIES.validate_json(response.content)
            if delivery.key == key
        ]

    def set_faults(self, **switches: object) -> None:
        """Change the external service's fault switches."""
        response = self.external.post("/admin/faults", json=switches)
        assert response.status_code == 200, response.text

    def reset_faults(self) -> None:
        """Put every fault switch of the external service back to its default."""
        self.set_faults(fail_next=0, status=503, delay_next=0, delay_s=0, dedupe=True)

    def log_lines(self, event: str, **fields: object) -> list[dict[str, object]]:
        """Every JSON log line any process wrote with this event and these field values."""
        found: list[dict[str, object]] = []
        for path in sorted(self._logs.iterdir()):
            for line in path.read_bytes().splitlines():
                try:
                    entry = LOG_LINE.validate_json(line)
                except ValidationError:
                    # uvicorn's own lines and tracebacks are not JSON.
                    continue
                if entry.get("event") == event and all(
                    entry.get(name) == value for name, value in fields.items()
                ):
                    found.append(entry)
        return found

    def _spawn(self, name: str, args: list[str], env: Mapping[str, str]) -> Proc:
        """Start `python <args>` in the stack's folder, logging to a file of its own."""
        log = self._next_log(name)
        full_env = self._env | dict(env) | ({"WORKER_ID": name} if "POOL" in env else {})
        with log.open("ab") as out:
            popen = subprocess.Popen(
                [sys.executable, *args], cwd=self._workdir, env=full_env, stdout=out, stderr=out
            )
        return Proc(name, popen, log, dict(env))

    def _next_log(self, name: str) -> Path:
        """A fresh log file, numbered in the order processes were started."""
        self._started += 1
        return self._logs / f"{self._started:03d}-{name}.log"

    def _tails(self, lines: int = 15) -> str:
        """The last lines of every log, for a failure message."""
        return "\n".join(
            f"--- {path.name}\n" + "\n".join(path.read_text().splitlines()[-lines:])
            for path in sorted(self._logs.iterdir())
        )


def _stop(procs: list[Proc]) -> None:
    """SIGTERM every process, then wait for each, killing one that outlives `STOP_S`."""
    for proc in procs:
        if proc.alive():
            proc.popen.terminate()
    for proc in procs:
        try:
            proc.popen.wait(timeout=STOP_S)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)


def _kill_tree(proc: Proc) -> None:
    """SIGKILL a process and the process group of every descendant it has.

    A worker forks each segment from its segment server, and both lead sessions of their own,
    so killing the worker alone leaves the segment running until it notices. The worker is
    frozen first, so it cannot ask for a segment between the look for descendants and the
    kill, and they are found while they are still in its tree.
    """
    proc.popen.send_signal(signal.SIGSTOP)
    pgrep = shutil.which("pgrep")
    assert pgrep is not None, "pgrep is not on PATH"
    descendants: list[str] = []
    parents = [str(proc.popen.pid)]
    while parents:
        found = subprocess.run(
            [pgrep, "-P", ",".join(parents)], capture_output=True, text=True, check=False
        ).stdout.split()
        descendants += found
        parents = found
    proc.popen.kill()
    proc.popen.wait()
    for child in descendants:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(int(child), signal.SIGKILL)
