from pathlib import Path

import pytest

from modules.workflows import RegistrationError, load_workflow_file
from modules.workflows.tests.examples import EXAMPLE_YAML, example, write


def test_loads_the_example_of_section_7(tmp_path: Path) -> None:
    file = example(tmp_path)
    assert (file.name, file.version) == ("ticket_triage", 1)
    assert file.description == "Classify a ticket, draft a reply, approve if high severity, send."
    (schedule,) = file.schedules
    assert (schedule.name, schedule.cron, schedule.tenant_id) == (
        "hourly-tenant-a",
        "0 * * * *",
        "7f3c1e0a",
    )
    assert schedule.input == {"ticket": {"subject": "...", "description": "..."}}
    assert file.concurrency is not None
    assert file.concurrency.max_runs == 20
    assert file.concurrency.per_tenant is not None
    assert (file.concurrency.per_tenant.max_runs, file.concurrency.per_tenant.overrides) == (
        5,
        {"7f3c1e0a": 15},
    )
    defaults = file.defaults
    assert defaults is not None
    assert (defaults.runs_on, defaults.timeout) == ("1c0.5m", 120.0)
    assert defaults.resources is not None
    assert (defaults.resources.cpu, defaults.resources.memory) == (250, 268435456)
    assert defaults.retry is not None
    assert (
        defaults.retry.max_attempts,
        defaults.retry.initial_delay,
        defaults.retry.backoff_factor,
        defaults.retry.max_delay,
    ) == (3, 1.0, 2.0, 60.0)
    send = file.nodes["send"]
    assert send.retry is not None
    assert (send.retry.max_attempts, send.retry.initial_delay) == (5, None)
    assert send.concurrency is not None
    assert send.concurrency.max == 4
    assert send.concurrency.per_tenant is not None
    assert (send.concurrency.per_tenant.max, send.concurrency.per_tenant.overrides) == (
        2,
        {"7f3c1e0a": 3},
    )


def test_only_name_and_version_are_required(tmp_path: Path) -> None:
    file = load_workflow_file(write(tmp_path, "name: bare\nversion: 2\n"))
    assert (file.description, file.schedules, file.concurrency, file.defaults, file.nodes) == (
        None,
        (),
        None,
        None,
        {},
    )


@pytest.mark.parametrize(
    "text",
    [
        EXAMPLE_YAML + "owner: me\n",
        EXAMPLE_YAML.replace("timeout: 120s", "timeout: 120"),
        EXAMPLE_YAML.replace("timeout: 120s", "timeout: soon"),
        EXAMPLE_YAML.replace("cpu: 250m", "cpu: 250x"),
        EXAMPLE_YAML.replace("max_attempts: 5", "max_attempts: 0"),
        EXAMPLE_YAML.replace("version: 1", "version: 0"),
        EXAMPLE_YAML.replace("version: 1", "version: true"),
        EXAMPLE_YAML.replace("version: 1", "version: '1'"),
        "name: [",
        "name: bare\nversion: 1\nconcurrency: {}\n",
        "name: bare\nversion: 1\nnodes: {a: {concurrency: {}}}\n",
    ],
)
def test_a_bad_file_is_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(RegistrationError) as err:
        load_workflow_file(write(tmp_path, text))
    assert err.value.code == "invalid_file"
    assert "workflow.yaml" in err.value.message


@pytest.mark.parametrize(
    "text",
    [
        EXAMPLE_YAML.replace("tenant_id: 7f3c1e0a", "tenant_id: 12345"),
        EXAMPLE_YAML.replace("7f3c1e0a: 15", "12345: 15"),
        EXAMPLE_YAML.replace("overrides: {7f3c1e0a: 3}", "overrides: {12345: 3}"),
    ],
)
def test_a_tenant_id_read_as_a_number_asks_for_quotes(tmp_path: Path, text: str) -> None:
    with pytest.raises(RegistrationError, match="quote tenant IDs"):
        load_workflow_file(write(tmp_path, text))


def test_a_quoted_numeric_tenant_id_is_kept_as_text(tmp_path: Path) -> None:
    text = EXAMPLE_YAML.replace("tenant_id: 7f3c1e0a", "tenant_id: '12345'")
    (schedule,) = load_workflow_file(write(tmp_path, text)).schedules
    assert schedule.tenant_id == "12345"
