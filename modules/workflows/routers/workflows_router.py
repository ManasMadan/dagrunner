"""The workflows route: what is registered, version by version (spec 17)."""

from collections.abc import Callable
from itertools import groupby

from fastapi import APIRouter

from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot
from modules.workflows.protocols.workflow_catalog_protocol import WorkflowCatalog
from modules.workflows.schemas.schedule_info import ScheduleInfo
from modules.workflows.schemas.workflow_info import WorkflowInfo
from modules.workflows.schemas.workflow_version_info import WorkflowVersionInfo


def workflows_router(catalog: Callable[[], WorkflowCatalog]) -> APIRouter:
    """Build `GET /workflows` over the registered snapshots."""
    router = APIRouter(tags=["meta"])

    @router.get("/workflows", operation_id="list_workflows")
    def list_workflows() -> list[WorkflowInfo]:
        """Every registered workflow with its versions, their nodes' pools, schedules and input
        schemas."""
        snapshots = catalog().workflows()
        return [
            workflow_info(name, list(versions))
            for name, versions in groupby(snapshots, key=lambda s: s.name)
        ]

    return router


def workflow_info(name: str, versions: list[WorkflowSnapshot]) -> WorkflowInfo:
    """One workflow's versions, which the catalog gives in version order."""
    return WorkflowInfo(
        name=name,
        latest=versions[-1].version,
        versions=[version_info(snapshot) for snapshot in versions],
    )


def version_info(snapshot: WorkflowSnapshot) -> WorkflowVersionInfo:
    """One version: its entry nodes, each node's pool, its schedules and its input schema."""
    return WorkflowVersionInfo(
        version=snapshot.version,
        description=snapshot.description,
        entry_nodes=list(snapshot.entry_nodes),
        nodes={name: node.runs_on for name, node in snapshot.nodes.items()},
        schedules=[
            ScheduleInfo(
                name=entry.name, cron=entry.cron, tenant_id=entry.tenant_id, input=entry.input
            )
            for entry in snapshot.schedules
        ],
        input_schema=snapshot.input_schema,
    )
