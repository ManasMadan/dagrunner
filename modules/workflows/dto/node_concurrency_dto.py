"""A node's limits on runs holding its slot."""

from collections.abc import Mapping
from dataclasses import dataclass

from core.types import TenantId


@dataclass(frozen=True, slots=True)
class NodeConcurrency:
    """The limits on runs holding one node's slot. `None` means no limit."""

    max: int | None
    per_tenant_max: int | None
    per_tenant_overrides: Mapping[TenantId, int]
