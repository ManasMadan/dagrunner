"""The body of `POST /runs`."""

from pydantic import BaseModel, ConfigDict, Field

from modules.runs.schemas.storable_text import ShortName, StorableObject

# Run versions are stored in a 32-bit column.
MAX_VERSION = 2**31 - 1


class SubmitBody(BaseModel):
    """A request to run a workflow: the latest version unless one is named."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "workflow": "ticket_triage",
                    "tenant_id": "acme",
                    "input": {"ticket": {"subject": "Refund", "description": "Charged twice"}},
                }
            ]
        },
    )

    workflow: ShortName
    version: int | None = Field(default=None, ge=1, le=MAX_VERSION)
    tenant_id: ShortName = "default"
    input: StorableObject
