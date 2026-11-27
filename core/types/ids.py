"""The ID types, so a run ID can never be passed where a tenant ID is expected."""

import uuid
from typing import NewType
from uuid import UUID

RunId = NewType("RunId", UUID)
TenantId = NewType("TenantId", str)


def new_run_id() -> RunId:
    """Return a fresh run ID. It is a UUIDv7, so run IDs sort by creation time."""
    return RunId(uuid.uuid7())
