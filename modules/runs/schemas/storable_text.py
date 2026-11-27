"""Text and JSON that Postgres can store, checked where a request enters.

Postgres refuses a NUL character in a text column and in a JSONB string or key, NaN and the
infinities in JSONB, and an index entry over about 2,700 bytes. Left unchecked, each would reach
the database and come back as a 500; refused here, it is the caller's 422. Each rule is a
constraint, so it is in the OpenAPI document too and a client can see it. Text that is not valid
UTF-8, a lone surrogate escaped in JSON, pydantic refuses already.
"""

from typing import Annotated

from pydantic import AllowInfNan, Field, StringConstraints

NO_NUL = StringConstraints(pattern=r"^[^\x00]*$")
# A name that goes into an index (workflow, tenant, idempotency key). 255 characters of UTF-8
# stay under the btree entry limit even at four bytes each.
SHORT_NAME_MAX = 255

type _Key = Annotated[str, NO_NUL]
type _Value = (
    bool
    | int
    | Annotated[float, AllowInfNan(False)]
    | Annotated[str, NO_NUL]
    | list[_Value]
    # A key outside the pattern is not "any other property": the document says there is none.
    | Annotated[dict[_Key, _Value], Field(json_schema_extra={"additionalProperties": False})]
    | None
)

StorableText = Annotated[str, NO_NUL]
NamedText = Annotated[str, StringConstraints(min_length=1), NO_NUL]
ShortName = Annotated[str, StringConstraints(min_length=1, max_length=SHORT_NAME_MAX), NO_NUL]
StorableObject = Annotated[
    dict[_Key, _Value], Field(json_schema_extra={"additionalProperties": False})
]
