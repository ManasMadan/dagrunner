"""A workflow's limits on runs in progress."""

from collections.abc import Mapping
from dataclasses import dataclass

from core.types import TenantId


@dataclass(frozen=True, slots=True)
class RunConcurrency:
    """The workflow-level limits on runs in progress. `None` means no limit."""

    max_runs: int | None
    per_tenant_max_runs: int | None
    per_tenant_overrides: Mapping[TenantId, int]
