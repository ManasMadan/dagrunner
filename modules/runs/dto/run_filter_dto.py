"""Which runs a listing returns."""

from dataclasses import dataclass

from core.types import TenantId
from modules.runs.enums.run_state import RunState


@dataclass(frozen=True, slots=True)
class RunFilter:
    """Which runs a listing returns. A field left as None does not filter."""

    workflow: str | None = None
    state: RunState | None = None
    tenant_id: TenantId | None = None
