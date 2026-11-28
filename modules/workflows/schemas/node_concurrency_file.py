"""A node's `concurrency` block."""

from typing import Self

from pydantic import PositiveInt, model_validator

from modules.workflows.schemas.strict_schema import Strict
from modules.workflows.schemas.tenant_node_limits_file import TenantNodeLimitsFile


class NodeConcurrencyFile(Strict):
    """A node's limits on runs holding its slot."""

    max: PositiveInt | None = None
    per_tenant: TenantNodeLimitsFile | None = None

    @model_validator(mode="after")
    def _gives_a_limit(self) -> Self:
        """Refuse an empty block, which reads like a limit but limits nothing."""
        if self.max is None and self.per_tenant is None:
            message = "a concurrency block must give `max` or `per_tenant`"
            raise ValueError(message)
        return self
