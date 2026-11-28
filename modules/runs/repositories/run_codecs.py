"""How the runs module's JSON columns turn into their DTOs and back.

An error is a `BaseError`, an exception rather than a plain value, so it is stored as its five
fields and rebuilt as a `BaseError` from them. The class it was raised as is not kept: errors
compare by those five fields, so the rebuilt one equals the one that was stored.
"""

from collections.abc import Mapping
from typing import TypedDict

from pydantic import TypeAdapter

from core.database.json_codec import JSON
from core.errors import BaseError
from core.types import JsonValue
from modules.runs.dto.approval_request_dto import ApprovalRequest
from modules.runs.dto.progress_dto import Progress
from modules.runs.dto.resume_dto import Resume


class _StoredError(TypedDict):
    """The five fields of an error, as its JSON column holds them."""

    type: str
    message: str
    permanent: bool
    node: str | None
    traceback: str | None


PROGRESS = TypeAdapter[Progress | None](Progress | None)
APPROVAL_REQUEST = TypeAdapter[ApprovalRequest | None](ApprovalRequest | None)
RESUME = TypeAdapter[Resume | None](Resume | None)
NODE_ATTEMPTS = TypeAdapter[Mapping[str, int]](Mapping[str, int])
_ERROR = TypeAdapter[_StoredError | None](_StoredError | None)


def dump_error(error: BaseError | None) -> JsonValue:
    """Turn an error into what is stored in its JSON column."""
    if error is None:
        return None
    stored = _StoredError(
        type=error.type,
        message=error.message,
        permanent=error.permanent,
        node=error.node,
        traceback=error.traceback,
    )
    return JSON.validate_json(_ERROR.dump_json(stored))


def load_error(value: object) -> BaseError | None:
    """Rebuild an error from its JSON column."""
    stored = _ERROR.validate_python(value)
    if stored is None:
        return None
    return BaseError(
        stored["message"],
        type=stored["type"],
        permanent=stored["permanent"],
        node=stored["node"],
        traceback=stored["traceback"],
    )
