"""One registered workflow, as `GET /workflows` shows it."""

from pydantic import BaseModel, ConfigDict

from modules.workflows.schemas.workflow_version_info import WorkflowVersionInfo


class WorkflowInfo(BaseModel):
    """A workflow, its latest version and every version registered, oldest first."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "example_workflow",
                    "latest": 1,
                    "versions": [
                        {
                            "version": 1,
                            "description": "Fetch, process on the large pool, store.",
                            "entry_nodes": ["fetch"],
                            "nodes": {"fetch": "1c0.5m", "process": "2c2m", "store": "1c0.5m"},
                            "schedules": [
                                {
                                    "name": "demo",
                                    "cron": "* * * * *",
                                    "tenant_id": "demo",
                                    "input": {"item_id": "item-42", "priority": "normal"},
                                }
                            ],
                        }
                    ],
                }
            ]
        }
    )

    name: str
    latest: int
    versions: list[WorkflowVersionInfo]
