"""What a caller sends to start a run."""

from dataclasses import dataclass

from core.types import JsonObject, TenantId


@dataclass(frozen=True, slots=True)
class SubmitRequest:
    """A request to run a workflow. `version` None means the latest one."""

    workflow: str
    version: int | None
    tenant_id: TenantId
    input: JsonObject
    idempotency_key: str | None
    traceparent: str | None
