"""The platform's settings, read once from the environment and the `.env` file."""

import os
import re
import socket
from functools import cache
from pathlib import Path
from typing import Literal, Self
from uuid import uuid4

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.logging import LogLevel

# One fault entry: `<workflow>.<node>:<point>@<attempt>`, with the attempt counted from 1.
FAULT_ENTRY = re.compile(r"\w+\.\w+:\w+@[1-9]\d*")


def _default_worker_id() -> str:
    """Name this process uniquely, so two workers never share an ID.

    The host and process ID say where it runs. The random suffix covers a restarted container
    that reuses both, which must not pass for the worker it replaced.
    """
    return f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:6]}"


class Settings(BaseSettings):
    """Every setting a dagrunner process reads. Each field maps to the upper-case env name."""

    # Every settings class reads the same `.env`, so each one skips the others' keys.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: SecretStr
    rabbitmq_url: SecretStr
    pool: str = "1c0.5m"
    worker_id: str = Field(default_factory=_default_worker_id)
    managers_package: str = "managers"
    workflows_dir: Path = Path("workflows")
    heartbeat_interval_s: float = Field(default=5.0, gt=0)
    heartbeat_timeout_s: float = Field(default=30.0, gt=0)
    cancel_grace_s: float = Field(default=5.0, gt=0)
    # `preloaded` forks each segment from a server that has the heavy modules imported;
    # `subprocess` starts a fresh Python for each, which costs about 3 s more per segment.
    segment_launcher: Literal["preloaded", "subprocess"] = "preloaded"
    default_node_timeout_s: float = Field(default=300.0, gt=0)
    default_retry_max_attempts: int = Field(default=3, gt=0)
    default_retry_initial_delay_s: float = Field(default=1.0, gt=0)
    # Below 1 each retry would wait less than the one before it.
    default_retry_backoff_factor: float = Field(default=2.0, ge=1)
    default_retry_max_delay_s: float = Field(default=60.0, gt=0)
    delivery_limit: int = Field(default=5, gt=0)
    consumer_timeout_s: float = Field(default=86400.0, gt=0)
    republish_after_s: float = Field(default=30.0, gt=0)
    result_max_bytes: int = Field(default=262144, gt=0)
    faults: str = ""
    health_file: Path | None = None
    # How long the scheduler's or a worker's loop may go without touching its health file
    # before the process exits, so Compose restarts it.
    stall_timeout_s: float = Field(default=60.0, gt=0)
    # The longest one SQL statement may run, and the longest one may wait for a lock, on the
    # engine the processes share; migrations and LangGraph's connections are not limited.
    db_statement_timeout_s: float = Field(default=30.0, gt=0)
    db_lock_timeout_s: float = Field(default=10.0, gt=0)
    otel_exporter_otlp_endpoint: str | None = None
    otel_export_timeout_s: float = Field(default=1.0, gt=0)
    service_namespace: str = "dagrunner"
    log_level: LogLevel = "INFO"

    @field_validator("health_file", "otel_exporter_otlp_endpoint", mode="before")
    @classmethod
    def _empty_means_off(cls, value: object) -> object:
        """Read an empty value as unset; otherwise `HEALTH_FILE=` would become the path `.`."""
        return None if value == "" else value

    @field_validator("faults")
    @classmethod
    def _check_faults(cls, value: str) -> str:
        """Reject a fault list with a malformed, empty or repeated entry, which would never fire."""
        if not value:
            return value
        entries = [entry.strip() for entry in value.split(",")]
        if "" in entries:
            raise ValueError(f"FAULTS has an empty entry: {value!r}")
        for entry in entries:
            if not FAULT_ENTRY.fullmatch(entry):
                raise ValueError(f"FAULTS entry {entry!r} is not workflow.node:point@attempt")
        repeated = sorted({entry for entry in entries if entries.count(entry) > 1})
        if repeated:
            raise ValueError(f"FAULTS lists an entry more than once: {', '.join(repeated)}")
        return value

    @model_validator(mode="after")
    def _check_heartbeat(self) -> Self:
        """A worker must get several heartbeats in before it can be presumed dead."""
        if self.heartbeat_timeout_s <= self.heartbeat_interval_s:
            raise ValueError("heartbeat_timeout_s must be longer than heartbeat_interval_s")
        return self

    @model_validator(mode="after")
    def _check_stall(self) -> Self:
        """One slow statement must fail on its own timeout before it can take the process down.

        A worker does not touch its health file while it claims, heartbeats or records a
        segment, so a stall limit at or under the statement timeout would kill it mid-segment.
        """
        if self.stall_timeout_s <= self.db_statement_timeout_s:
            raise ValueError("stall_timeout_s must be longer than db_statement_timeout_s")
        return self

    @property
    def psycopg_url(self) -> str:
        """Return the database URL without SQLAlchemy's driver suffix, the form psycopg takes."""
        scheme, separator, rest = self.database_url.get_secret_value().partition("://")
        return f"{scheme.split('+', 1)[0]}{separator}{rest}"

    @property
    def fault_set(self) -> frozenset[str]:
        """Return the `faults` entries as a set; the validator has already checked each one."""
        return frozenset(entry.strip() for entry in self.faults.split(",") if self.faults)


def load_settings[T: BaseSettings](settings_class: type[T]) -> T:
    """Build a settings class from the environment and `.env` alone.

    A required field such as `database_url` has no default because the environment must supply
    it. The type checker reads the class's constructor and would demand it as an argument, so I
    build the class through its `BaseSettings` bound, which takes none.
    """
    return settings_class()


@cache
def get_settings() -> Settings:
    """Read the platform settings once per process; only composition files call this."""
    return load_settings(Settings)
