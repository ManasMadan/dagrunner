"""The wire format of a run message: only `{"run_id": "<uuid>"}` is accepted."""

import pytest

from core.broker import MalformedMessage, RunMessage
from core.broker.run_message_codec import decode, encode
from core.types import new_run_id

RUN = new_run_id()
UUID_BYTES = str(RUN).encode()


def test_encode_decode_round_trip() -> None:
    """A message survives being encoded and decoded."""
    assert decode(encode(RunMessage(RUN))) == RunMessage(RUN)


def test_encode_writes_only_the_run_id() -> None:
    """The body is the run ID and nothing else, so it can never carry stale data."""
    assert encode(RunMessage(RUN)) == b'{"run_id": "%s"}' % UUID_BYTES


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"\xff\xfe",
        b'{"run_id": 5}',
        b'{"run_id": "x"}',
        b"[]",
        b"{}",
        b'{"run_id": "%s", "extra": 1}' % UUID_BYTES,
    ],
)
def test_decode_refuses_anything_else(body: bytes) -> None:
    """Any other body is refused with `MalformedMessage`."""
    with pytest.raises(MalformedMessage):
        decode(body)
