"""The JSON adapters every repository shares, and how a value is turned into a JSON column.

A JSONB column comes out as an unchecked value, so every one is parsed by a pydantic
`TypeAdapter` on the way out. A repository never hands out a raw dictionary.
"""

from pydantic import TypeAdapter

from core.types import JsonObject, JsonValue

type OptionalJsonObject = JsonObject | None

JSON = TypeAdapter[JsonValue](JsonValue)
JSON_OBJECT = TypeAdapter[JsonObject](JsonObject)
OPTIONAL_JSON_OBJECT = TypeAdapter[OptionalJsonObject](OptionalJsonObject)


def dump[T](adapter: TypeAdapter[T], value: T) -> JsonValue:
    """Turn a value into what is stored in its JSON column.

    It goes through JSON text because `dump_json` is typed and `dump_python` is not.
    """
    return JSON.validate_json(adapter.dump_json(value))
