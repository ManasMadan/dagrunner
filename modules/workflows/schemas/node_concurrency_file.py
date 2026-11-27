"""A node's `concurrency` block."""

from pydantic import PositiveInt

from modules.workflows.schemas.strict_schema import Strict
from modules.workflows.schemas.tenant_node_limits_file import TenantNodeLimitsFile


class NodeConcurrencyFile(Strict):
    """A node's limits on runs holding its slot."""

    max: PositiveInt | None = None
    per_tenant: TenantNodeLimitsFile | None = None
