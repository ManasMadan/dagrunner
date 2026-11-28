"""One message on a ticket's thread."""

from dataclasses import dataclass
from datetime import datetime

from helpdesk.enums.author import Author


@dataclass(frozen=True, slots=True)
class Message:
    """One message: who wrote it, the name they go by (empty for the helpdesk), what and when,
    and whether it is the workflow's acknowledgement, which the workflow's own thread leaves
    out."""

    author: Author
    name: str
    body: str
    at: datetime
    acknowledgement: bool = False
