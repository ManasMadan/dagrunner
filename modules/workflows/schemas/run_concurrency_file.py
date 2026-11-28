"""The workflow's `concurrency` block."""

from typing import Self

from pydantic import PositiveInt, model_validator

from modules.workflows.schemas.strict_schema import Strict
from modules.workflows.schemas.tenant_run_limits_file import TenantRunLimitsFile


class RunConcurrencyFile(Strict):
    """The workflow's limits on runs in progress."""

    max_runs: PositiveInt | None = None
    per_tenant: TenantRunLimitsFile | None = None

    @model_validator(mode="after")
    def _gives_a_limit(self) -> Self:
        """Refuse an empty block, which reads like a limit but limits nothing."""
        if self.max_runs is None and self.per_tenant is None:
            message = "a concurrency block must give `max_runs` or `per_tenant`"
            raise ValueError(message)
        return self
