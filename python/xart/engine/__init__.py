"""Persistent, evidence-based Shad Sender engine."""

from .constants import (
    DELIVERY_CONFIRMED_FAILED,
    DELIVERY_CONFIRMED_SENT,
    DELIVERY_RATE_LIMITED,
    DELIVERY_UNKNOWN,
)
from .schema import DeliveryDB
from .verdict import DeliveryVerdict, classify_send_attempt

__all__ = [
    "DeliveryDB",
    "DeliveryVerdict",
    "classify_send_attempt",
    "DELIVERY_CONFIRMED_SENT",
    "DELIVERY_CONFIRMED_FAILED",
    "DELIVERY_UNKNOWN",
    "DELIVERY_RATE_LIMITED",
]
