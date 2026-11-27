"""A stand-in for someone else's system, which the ticket_triage workflow sends its replies to.

Thin like every module's: the app, the store and the routers load FastAPI or SQLAlchemy, so
they are imported by file path, from `external.external_module`.
"""

from external.dto.faults_dto import Faults
from external.dto.stored_delivery_dto import JsonObject, JsonValue, StoredDelivery
from external.errors.base_error import ExternalError
from external.errors.failed_on_purpose_error import FailedOnPurpose
from external.protocols.deliveries_protocol import Deliveries
from external.protocols.fault_board_protocol import FaultSwitchboard
from external.protocols.receive_delivery_protocol import DeliveryReceiver
from external.schemas.external_settings import ExternalSettings

__all__ = [
    "Deliveries",
    "DeliveryReceiver",
    "ExternalError",
    "ExternalSettings",
    "FailedOnPurpose",
    "FaultSwitchboard",
    "Faults",
    "JsonObject",
    "JsonValue",
    "StoredDelivery",
]
