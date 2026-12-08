"""Errors of recording deliveries, which backends translate their clients' into."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.recording.delivery.backends.base import DeliveryResult


class DeliveryError(Exception):
    """The delivery fails.

    Once something exists at the destination, e.g. the file is uploaded but not
    shared, the error carries it in `result`: the delivery is then saved as
    partially delivered, not failed.
    """

    def __init__(self, message: str, *, result: DeliveryResult | None = None):
        super().__init__(message)
        self.result = result


class DeliveryInvalidBackendError(DeliveryError):
    """Unknown alias, class not importable, or invalid PARAMETERS."""


class DeliveryAuthenticationError(DeliveryError):
    """No usable credential to deliver on behalf of the user."""


class DeliveryTemporaryError(DeliveryError):
    """Worth another attempt: a timeout, a 429 or a 5xx.

    Only raised while nothing exists at the destination yet.
    """
