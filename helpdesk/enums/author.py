"""Who wrote a message on a ticket's thread."""

from enum import StrEnum


class Author(StrEnum):
    """Who wrote a message: the customer, the workflow's assistant, an admin, or the helpdesk."""

    CUSTOMER = "customer"
    ASSISTANT = "assistant"
    ADMIN = "admin"
    SYSTEM = "system"
