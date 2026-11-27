"""How an error is stored in its JSON column and rebuilt from it."""

import json

import pytest

from core.database.json_codec import JSON
from core.errors import BaseError
from modules.retry import PermanentError
from modules.runs.repositories.run_codecs import dump_error, load_error


@pytest.mark.parametrize(
    "error",
    [
        PermanentError("bad input", node="send", traceback="Traceback ..."),
        BaseError("slow", type="TimeoutError"),
    ],
)
def test_an_error_round_trips_through_its_five_fields(error: BaseError) -> None:
    stored = dump_error(error)
    assert stored == {
        "type": error.type,
        "message": error.message,
        "permanent": error.permanent,
        "node": error.node,
        "traceback": error.traceback,
    }
    # The column is JSONB, so what goes in must survive a trip through JSON text.
    loaded = load_error(JSON.validate_json(json.dumps(stored)))
    assert loaded == error
    assert type(loaded) is BaseError
    assert str(loaded) == error.message


def test_no_error_is_stored_as_null() -> None:
    assert dump_error(None) is None
    assert load_error(None) is None


def test_a_column_that_is_not_an_error_is_refused() -> None:
    with pytest.raises(ValueError, match="permanent"):
        load_error({"type": "x", "message": "m", "node": None, "traceback": None})
