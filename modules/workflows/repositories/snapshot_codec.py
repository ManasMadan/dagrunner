"""How a workflow snapshot turns into its columns and back.

The snapshot's identity and hashes have their own columns, so the `settings` column holds the
rest.
"""

from pydantic import TypeAdapter

from core.database.json_codec import JSON, JSON_OBJECT
from core.types import JsonObject, JsonValue
from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot

SNAPSHOT = TypeAdapter(WorkflowSnapshot)
SNAPSHOT_COLUMNS = frozenset({"name", "version", "graph_hash", "content_hash"})


def dump_settings(snapshot: WorkflowSnapshot) -> JsonValue:
    """Turn a snapshot into its `settings` column, leaving out what has its own column."""
    return JSON.validate_json(SNAPSHOT.dump_json(snapshot, exclude=set(SNAPSHOT_COLUMNS)))


def load_snapshot(
    name: str, version: int, settings: object, graph_hash: str, content_hash: str
) -> WorkflowSnapshot:
    """Rebuild a snapshot from its columns."""
    fields = JSON_OBJECT.validate_python(settings)
    identity: JsonObject = {
        "name": name,
        "version": version,
        "graph_hash": graph_hash,
        "content_hash": content_hash,
    }
    return SNAPSHOT.validate_python(fields | identity)
