"""One message of a ticket, as `GET /api/tickets/{id}` shows it."""

from datetime import datetime

from pydantic import BaseModel


class MessageAnswer(BaseModel):
    """Who wrote a message, under what name, what it says and when."""

    author: str
    name: str
    body: str
    at: datetime
