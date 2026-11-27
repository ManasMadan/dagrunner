import importlib
import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from pydantic import TypeAdapter

from managers.ticket_triage.tests.support import OUTAGE, ExternalService
from modules.graph import LocalResult

ROOT = Path(__file__).parents[3]
FINAL = TypeAdapter(LocalResult)


def without_urls(environ: Mapping[str, str]) -> dict[str, str]:
    """Copy the environment without the platform's database and broker URLs."""
    return {k: v for k, v in environ.items() if k not in {"DATABASE_URL", "RABBITMQ_URL"}}


def test_main_prints_the_final_state(tmp_path: Path, external: ExternalService) -> None:
    """`python -m managers.ticket_triage` runs the graph locally and prints how it ended."""
    ticket = tmp_path / "ticket.json"
    ticket.write_text(json.dumps(OUTAGE))
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "managers.ticket_triage",
            "--input",
            str(ticket),
            "--decision",
            "approve",
        ],
        # Away from the repo, so no .env is read, and with no database or broker URL: the
        # local runner needs neither.
        cwd=tmp_path,
        env=without_urls(os.environ) | {"PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    result = FINAL.validate_json(done.stdout.splitlines()[-1])
    assert result.state == "succeeded"
    assert result.values["approved_by"] == "local"
    assert len(external.deliveries()) == 1


def test_importing_the_module_runs_nothing() -> None:
    """Only `python -m` runs the command; an import just defines it."""
    module = importlib.import_module("managers.ticket_triage.__main__")
    assert hasattr(module, "main")
