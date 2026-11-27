"""The workflow's `concurrency` block."""

from pydantic import PositiveInt

from modules.workflows.schemas.strict_schema import Strict
from modules.workflows.schemas.tenant_run_limits_file import TenantRunLimitsFile


class RunConcurrencyFile(Strict):
    """The workflow's limits on runs in progress."""

    max_runs: PositiveInt | None = None
    per_tenant: TenantRunLimitsFile | None = None
