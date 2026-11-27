"""What `GET /runs` answers."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from modules.runs.schemas.run_summary import RUN_SUMMARY_EXAMPLE, RunSummary


class RunPage(BaseModel):
    """One page of runs, newest first. `next_cursor` fetches the next page; None ends the list."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [RUN_SUMMARY_EXAMPLE],
                    "next_cursor": "019a6b2e-7c1d-7f3a-9b2e-4c5d6e7f8a9b",
                }
            ]
        }
    )

    items: list[RunSummary]
    next_cursor: UUID | None
