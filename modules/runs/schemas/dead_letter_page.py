"""What `GET /dead-letters` answers."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from modules.runs.schemas.dead_letter import DeadLetter


class DeadLetterPage(BaseModel):
    """One page of failed runs, newest first. `next_cursor` fetches the next; None ends it."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [
                        {
                            "run_id": "019a6b2e-7c1d-7f3a-9b2e-4c5d6e7f8a9b",
                            "workflow": "example_workflow",
                            "version": 1,
                            "tenant_id": "acme",
                            "node": "send",
                            "attempt": 3,
                            "error": {
                                "type": "HTTPStatusError",
                                "message": "503 Service Unavailable",
                                "permanent": False,
                                "node": "send",
                            },
                            "finished_at": "2026-11-27T09:01:00Z",
                        }
                    ],
                    "next_cursor": None,
                }
            ]
        }
    )

    items: list[DeadLetter]
    next_cursor: UUID | None
