"""One registered workflow, as `GET /workflows` shows it."""

from pydantic import BaseModel, ConfigDict

from modules.workflows.schemas.workflow_version_info import WorkflowVersionInfo


class WorkflowInfo(BaseModel):
    """A workflow, its latest version and every version registered, oldest first."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "video_transcode",
                    "latest": 1,
                    "versions": [
                        {
                            "version": 1,
                            "description": "Split, transcode on the large pool, publish.",
                            "entry_nodes": ["split"],
                            "nodes": {"split": "1c0.5m", "transcode": "2c2m", "publish": "1c0.5m"},
                            "schedules": [
                                {
                                    "name": "demo",
                                    "cron": "* * * * *",
                                    "tenant_id": "demo",
                                    "input": {"video_id": "v1", "chunks": 4},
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
