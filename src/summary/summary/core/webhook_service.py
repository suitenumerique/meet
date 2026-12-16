"""Service for delivering content to external destinations."""

import json
import logging

import requests

from summary.core.config import get_settings
from summary.core.exceptions import request_error_class
from summary.core.privacy import dump_for_transport
from summary.core.shared_models import (
    WebhookPayloads,
)

settings = get_settings()

logger = logging.getLogger(__name__)


def call_webhook_v2(
    *,
    tenant_id: str,
    payload: WebhookPayloads,
) -> None:
    """Call webhook with a payload to a specific tenant.

    Request is performed without retry, retry should be handled at the task level.
    """
    tenant = settings.get_authorized_tenant(tenant_id=tenant_id)

    logger.debug("Submitting to %s", tenant.webhook_url)
    logger.debug("Request payload: %s", payload.model_dump_json(indent=2))

    try:
        response = requests.post(
            tenant.webhook_url,
            json=dump_for_transport(payload),
            headers={
                "Authorization": f"Bearer {tenant.webhook_api_key.get_secret_value()}",
                "User-Agent": settings.app_external_user_agent,
            },
            timeout=(10, 20),
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        error_class = request_error_class(exc)
        error = error_class(
            "Webhook delivery failed",
            tenant.webhook_url,
            type(exc).__name__,
            status_code,
        )
        logger.error("%s", error, extra={"upstream_url": error.upstream_url})
        raise error from None

    try:
        response_data = response.json()
        document_id = response_data.get("id", "N/A")
    except (json.JSONDecodeError, AttributeError):
        document_id = "Unable to parse response"
        response_data = response.text

    logger.info(
        "Delivery success | Document %s submitted (HTTP %s)",
        document_id,
        response.status_code,
    )
    logger.debug("Full response: %s", response_data)
