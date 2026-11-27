"""The `per_tenant` block of a workflow's `concurrency`."""

from pydantic import Field, PositiveInt

from modules.workflows.schemas.strict_schema import Strict, TenantKey


class TenantRunLimitsFile(Strict):
    """The per-tenant limit on runs in progress, with overrides keyed by tenant ID."""

    max_runs: PositiveInt | None = None
    overrides: dict[TenantKey, PositiveInt] = Field(default_factory=dict)
