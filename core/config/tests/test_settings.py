import os
import re
import socket
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import ValidationError
from pydantic_settings import BaseSettings

from core.config import LlmSettings, Settings, get_settings, load_settings
from external import ExternalSettings
from helpdesk import HelpdeskSettings as HelpdeskAppSettings
from managers.helpdesk.settings import HelpdeskSettings as HelpdeskWorkflowSettings
from managers.ticket_triage.settings import TriageSettings

# Each process's own settings class is listed here, so `.env.example` covers it too.
ALL_SETTINGS: tuple[type[BaseSettings], ...] = (
    Settings,
    LlmSettings,
    ExternalSettings,
    HelpdeskAppSettings,
    TriageSettings,
    HelpdeskWorkflowSettings,
)

ENV_EXAMPLE = Path(__file__).parents[3] / ".env.example"
COMPOSE_FILE = Path(__file__).parents[3] / "docker-compose.yml"
# A value Compose itself reads from the environment or `.env`, such as `${API_HOST_PORT:-8000}`.
COMPOSE_VARIABLE = re.compile(r"\$\{([A-Z][A-Z0-9_]*):-")
# A setting line in `.env.example`, either set (`KEY=value`) or left at its code default (`# KEY=`).
# Keys read from the environment by a library rather than by a settings class: the provider's
# LangChain package reads its own API key, and Compose passes `.env` to every service.
LIBRARY_KEYS = {"ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY"}
SETTING_LINE = re.compile(r"^(?:# )?([A-Z][A-Z0-9_]*)=")


def build[T: BaseSettings](settings_class: type[T], env_file: Path | None = None) -> T:
    """Build settings from the environment, never from a developer's own `.env`."""
    return settings_class(_env_file=env_file)


class SettingsBuilder:
    """Builds `Settings` after putting the given values in the environment, as a process would."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Set values through `monkeypatch`, so each test's environment is undone after it."""
        self._monkeypatch = monkeypatch

    def __call__(self, env_file: Path | None = None, **values: str | float | Path) -> Settings:
        """Set each value as its upper-case env var, then build."""
        for name, value in values.items():
            self._monkeypatch.setenv(name.upper(), str(value))
        return build(Settings, env_file)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Hide the developer's own env vars and set the two required URLs."""
    for cls in ALL_SETTINGS:
        for name in cls.model_fields:
            monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p4ss@h/db")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://u:p4ss@h")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> SettingsBuilder:
    """Return a builder for `Settings` that reads no `.env` unless given one."""
    return SettingsBuilder(monkeypatch)


def test_defaults(settings: SettingsBuilder) -> None:
    s = settings()
    assert s.model_dump(exclude={"worker_id", "database_url", "rabbitmq_url"}) == {
        "pool": "1c0.5m",
        "managers_package": "managers",
        "workflows_dir": Path("workflows"),
        "heartbeat_interval_s": 5.0,
        "heartbeat_timeout_s": 30.0,
        "cancel_grace_s": 5.0,
        "segment_launcher": "preloaded",
        "default_node_timeout_s": 300.0,
        "default_retry_max_attempts": 3,
        "default_retry_initial_delay_s": 1.0,
        "default_retry_backoff_factor": 2.0,
        "default_retry_max_delay_s": 60.0,
        "delivery_limit": 5,
        "consumer_timeout_s": 86400.0,
        "republish_after_s": 30.0,
        "result_max_bytes": 262144,
        "faults": "",
        "health_file": None,
        "stall_timeout_s": 60.0,
        "db_statement_timeout_s": 30.0,
        "db_lock_timeout_s": 10.0,
        "otel_exporter_otlp_endpoint": None,
        "otel_export_timeout_s": 1.0,
        "service_namespace": "dagrunner",
        "log_level": "INFO",
    }
    assert s.psycopg_url == "postgresql://u:p4ss@h/db"


def test_a_plain_postgres_url_is_already_in_psycopg_form(settings: SettingsBuilder) -> None:
    assert settings(database_url="postgresql://u:p@h/db").psycopg_url == "postgresql://u:p@h/db"


def test_the_urls_are_hidden_when_settings_are_printed(settings: SettingsBuilder) -> None:
    s = settings()
    assert "p4ss" not in repr(s)
    assert "p4ss" not in str(s)


def test_the_default_worker_id_names_the_host_the_process_and_a_random_suffix(
    settings: SettingsBuilder,
) -> None:
    first, second = settings().worker_id, settings().worker_id
    assert re.fullmatch(rf"{re.escape(socket.gethostname())}:{os.getpid()}:[0-9a-f]{{6}}", first)
    assert first != second


def test_env_overrides(monkeypatch: pytest.MonkeyPatch, settings: SettingsBuilder) -> None:
    monkeypatch.setenv("HEARTBEAT_TIMEOUT_S", "40")
    assert settings().heartbeat_timeout_s == 40.0


def test_an_empty_env_var_beats_a_set_env_file_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settings: SettingsBuilder
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("FAULTS=a.b:c@1\nPOOL=2c2m\n")
    monkeypatch.setenv("FAULTS", "")
    s = settings(env_file)
    assert (s.fault_set, s.pool) == (frozenset(), "2c2m")


def test_an_empty_health_file_or_endpoint_turns_the_feature_off(
    monkeypatch: pytest.MonkeyPatch, settings: SettingsBuilder
) -> None:
    monkeypatch.setenv("HEALTH_FILE", "")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    s = settings()
    assert (s.health_file, s.otel_exporter_otlp_endpoint) == (None, None)


def test_a_set_health_file_and_endpoint_are_kept(tmp_path: Path, settings: SettingsBuilder) -> None:
    s = settings(health_file=tmp_path / "health", otel_exporter_otlp_endpoint="http://lgtm:4318")
    assert (s.health_file, s.otel_exporter_otlp_endpoint) == (
        tmp_path / "health",
        "http://lgtm:4318",
    )


def test_faults_parse_to_a_set(settings: SettingsBuilder) -> None:
    s = settings(faults="a.b:c@1, d.e:f@2")
    assert s.fault_set == frozenset({"a.b:c@1", "d.e:f@2"})


def test_no_faults_is_an_empty_set(settings: SettingsBuilder) -> None:
    assert settings().fault_set == frozenset()


@pytest.mark.parametrize(
    "faults",
    ["a.b:c", "a.b:c@0", "a:c@1", "a.b@1", "a.b:c@x", "a.b:c@1 d.e:f@2"],
    ids=["no-attempt", "attempt-zero", "no-node", "no-point", "attempt-not-a-number", "no-comma"],
)
def test_a_malformed_fault_entry_is_rejected(faults: str, settings: SettingsBuilder) -> None:
    with pytest.raises(ValidationError, match=r"workflow\.node:point@attempt"):
        settings(faults=faults)


@pytest.mark.parametrize("faults", ["a.b:c@1,,d.e:f@2", "a.b:c@1,", ","])
def test_an_empty_fault_entry_is_rejected(faults: str, settings: SettingsBuilder) -> None:
    with pytest.raises(ValidationError, match="empty entry"):
        settings(faults=faults)


def test_a_repeated_fault_entry_is_rejected(settings: SettingsBuilder) -> None:
    with pytest.raises(ValidationError, match=r"more than once: a\.b:c@1"):
        settings(faults="a.b:c@1, d.e:f@2, a.b:c@1")


@pytest.mark.parametrize(
    "field",
    [
        "heartbeat_interval_s",
        "heartbeat_timeout_s",
        "cancel_grace_s",
        "default_node_timeout_s",
        "default_retry_max_attempts",
        "default_retry_initial_delay_s",
        "default_retry_max_delay_s",
        "delivery_limit",
        "consumer_timeout_s",
        "republish_after_s",
        "result_max_bytes",
        "otel_export_timeout_s",
    ],
)
def test_durations_counts_and_limits_must_be_positive(
    field: str, monkeypatch: pytest.MonkeyPatch, settings: SettingsBuilder
) -> None:
    monkeypatch.setenv(field.upper(), "0")
    with pytest.raises(ValidationError, match=field):
        settings()


def test_the_backoff_factor_never_shrinks_the_delay(settings: SettingsBuilder) -> None:
    with pytest.raises(ValidationError, match="default_retry_backoff_factor"):
        settings(default_retry_backoff_factor=0.5)
    assert settings(default_retry_backoff_factor=1).default_retry_backoff_factor == 1.0


def llm_settings(monkeypatch: pytest.MonkeyPatch, **values: str) -> LlmSettings:
    """Build `LlmSettings` after putting `values` in the environment as upper-case env vars."""
    for name, value in values.items():
        monkeypatch.setenv(name.upper(), value)
    return build(LlmSettings)


def test_the_llm_settings_default_to_the_mock_and_need_no_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.delenv("RABBITMQ_URL")
    assert llm_settings(monkeypatch).model_dump() == {
        "llm_mode": "mock",
        "llm_model": "",
        "mock_llm_delay_s": 0.0,
    }


def test_the_mock_delay_may_be_zero_but_not_negative(monkeypatch: pytest.MonkeyPatch) -> None:
    assert llm_settings(monkeypatch, mock_llm_delay_s="0").mock_llm_delay_s == 0.0
    with pytest.raises(ValidationError, match="mock_llm_delay_s"):
        llm_settings(monkeypatch, mock_llm_delay_s="-1")


@pytest.mark.parametrize("timeout_s", [5, 4])
def test_the_heartbeat_timeout_must_exceed_the_interval(
    timeout_s: int, settings: SettingsBuilder
) -> None:
    with pytest.raises(ValidationError, match="heartbeat_timeout_s"):
        settings(heartbeat_interval_s=5, heartbeat_timeout_s=timeout_s)


@pytest.mark.parametrize("stall_s", [30, 20])
def test_the_stall_timeout_must_exceed_the_statement_timeout(
    stall_s: int, settings: SettingsBuilder
) -> None:
    """A slow statement must fail on its own before the stall limit ends the process."""
    with pytest.raises(ValidationError, match="stall_timeout_s"):
        settings(db_statement_timeout_s=30, stall_timeout_s=stall_s)


def test_real_llm_mode_needs_a_model(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError, match="LLM_MODEL"):
        llm_settings(monkeypatch, llm_mode="real")
    real = llm_settings(monkeypatch, llm_mode="real", llm_model="provider:model")
    assert real.llm_model == "provider:model"


def test_an_unknown_log_level_is_rejected(settings: SettingsBuilder) -> None:
    with pytest.raises(ValidationError, match="log_level"):
        settings(log_level="LOUD")


def test_get_settings_reads_the_environment_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # get_settings reads `.env` from the working directory, so I move to an empty one.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", "postgresql://h/db")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://h")
    first = get_settings()
    monkeypatch.setenv("DATABASE_URL", "postgresql://other/db")
    assert get_settings() is first
    assert first.psycopg_url == "postgresql://h/db"


def test_load_settings_fails_when_a_required_value_is_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(ValidationError, match="database_url"):
        load_settings(Settings)


def test_every_setting_is_documented() -> None:
    """`.env.example` lists every settings field, every value Compose reads and the keys a
    library reads, and no more."""
    lines = ENV_EXAMPLE.read_text().splitlines()
    keys = [match[1] for line in lines if (match := SETTING_LINE.match(line))]
    fields = {name.upper() for cls in ALL_SETTINGS for name in cls.model_fields}
    compose = set(COMPOSE_VARIABLE.findall(COMPOSE_FILE.read_text()))
    assert sorted(keys) == sorted(fields | compose | LIBRARY_KEYS)
    for index, line in enumerate(lines):
        if SETTING_LINE.match(line):
            above = lines[index - 1]
            assert above.startswith("# "), f"{line} needs a comment above it"
            assert not SETTING_LINE.match(above), f"{line} needs a comment above it"
