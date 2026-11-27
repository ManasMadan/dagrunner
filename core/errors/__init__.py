"""The base of every error in the repo."""

from core.errors.base_error import BaseError
from core.errors.invalid_entity_error import InvalidEntity

__all__ = ["BaseError", "InvalidEntity"]
