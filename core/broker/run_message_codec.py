"""The wire format of a run message: `{"run_id": "<uuid>"}` as JSON."""

import json
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

from core.broker.dto.run_message_dto import RunMessage
from core.broker.errors.malformed_message_error import MalformedMessage
from core.types import RunId

# Enough of a bad body to recognise it in an error or a log line, without carrying a large one.
SHOWN_BODY_BYTES = 200


class _Body(BaseModel):
    """The only body accepted: `{"run_id": "<uuid>"}`, with no other field."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    run_id: UUID


def encode(message: RunMessage) -> bytes:
    """Return the message as the JSON body that goes on the wire."""
    return json.dumps({"run_id": str(message.run_id)}).encode()


def decode(body: bytes) -> RunMessage:
    """Read a body back into a message, raising `MalformedMessage` for anything else."""
    try:
        return RunMessage(RunId(_Body.model_validate_json(body).run_id))
    except ValidationError as error:
        raise MalformedMessage(f"not a run message: {body[:SHOWN_BODY_BYTES]!r}") from error
