"""The `per_tenant` block of a node's `concurrency`."""

from pydantic import Field, PositiveInt

from modules.workflows.schemas.strict_schema import Strict, TenantKey


class TenantNodeLimitsFile(Strict):
    """The per-tenant limit on runs holding a node's slot, with overrides keyed by tenant ID."""

    max: PositiveInt | None = None
    overrides: dict[TenantKey, PositiveInt] = Field(default_factory=dict)
