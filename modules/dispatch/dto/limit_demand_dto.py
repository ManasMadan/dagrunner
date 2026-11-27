"""One limit that applies to a run: what to lock, what to count and how many may hold it."""

from dataclasses import dataclass

from core.types import TenantId


@dataclass(frozen=True, slots=True)
class LimitDemand:
    """A limit a run must fit under before it moves on.

    `key` names the advisory lock. The count is of the workflow's runs in progress when `node`
    is None, else of its runs holding that node's slot; for one tenant when `tenant_id` is set.
    Counts go by workflow name, across versions (spec section 6, point 23).
    """

    key: str
    limit: int
    workflow_name: str
    node: str | None
    tenant_id: TenantId | None
