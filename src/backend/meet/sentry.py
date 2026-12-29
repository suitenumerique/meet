"""
Sentry configuration.

Large parts of this code are duplicated from src/summary/summary/core/sentry.py.
"""

import re

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import ignore_logger
from sentry_sdk.scrubber import DEFAULT_DENYLIST, DEFAULT_PII_DENYLIST, EventScrubber

from meet.privacy import redact_url

URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
# The signature of a presigned S3 URL.
SIGNATURE_PATTERN = re.compile(r"((?:X-Amz-)?Signature=)[^&\s\"'<>]+", re.IGNORECASE)

# Exact names (case-insensitive) of variables and dict keys to redact.
SENSITIVE_DATA_DENYLIST = [
    # Raw payloads and serialized bodies
    "data",
    "validated_data",
    "body",
    "payload",
    "json",  # requests internals
    "msg",  # http.client internals, holds the raw request headers
    "args",
    "kwargs",
    "response",
    "res",
    # Secrets and tokens
    "client_secret",
    "api_secret",
    "access_token",
    "auth_header",
    "auth_parts",
    "parts",  # split Authorization header
    "transit_token",
    "transit_token_data",
    "session_data",
    "pin_code",
    # Meeting content
    "title",
    # Signed / pre-authenticated URLs
    "cloud_storage_url",
    "policy",
]


def build_event_scrubber() -> EventScrubber:
    """Build the scrubber redacting meeting content and personal data."""
    return EventScrubber(
        denylist=DEFAULT_DENYLIST + SENSITIVE_DATA_DENYLIST,
        pii_denylist=DEFAULT_PII_DENYLIST,
        recursive=True,
    )


def init_sentry(dsn, release, environment, traces_sample_rate) -> None:
    """Initialize Sentry if enabled in the settings."""
    sentry_sdk.init(
        dsn=dsn,
        release=release,
        environment=environment,
        traces_sample_rate=traces_sample_rate,
        integrations=[
            DjangoIntegration(
                transaction_style="url",
                middleware_spans=True,
                cache_spans=True,
            )
        ],
        # Request bodies can carry meeting content or personal data.
        max_request_body_size="never",
        before_send=before_send,
        before_send_transaction=before_send,
        before_breadcrumb=before_breadcrumb,
        event_scrubber=build_event_scrubber(),
    )
    sentry_sdk.set_tag("application", "backend")

    # Ignore the logs added by the DockerflowMiddleware
    ignore_logger("request.summary")
    # Audit events are a data stream, not errors to report
    ignore_logger("audit")


def _scrub_strings(value):
    """Remove URL credentials, queries and fragments throughout an event."""
    if isinstance(value, str):
        value = URL_PATTERN.sub(lambda m: redact_url(m.group()), value)
        # Connection errors only hold the path and query of the URL, without its host.
        return SIGNATURE_PATTERN.sub(r"\1[redacted]", value)
    if isinstance(value, dict):
        return {key: _scrub_strings(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_strings(item) for item in value]
    return value


def before_send(event, hint):
    """Keep scrubbed event text."""
    del hint
    request = event.get("request", {})
    request.pop("data", None)
    request.pop("query_string", None)
    # The HTTP integration stores these separately from the URL string.
    for span in event.get("spans", ()):
        data = span.get("data") or {}
        data.pop("http.query", None)
        data.pop("http.fragment", None)
    return _scrub_strings(event)


def before_breadcrumb(crumb, hint):
    """Drop arbitrary breadcrumb text and scrub URLs in structured data."""
    del hint
    crumb.pop("message", None)
    crumb.pop("data", None)
    return _scrub_strings(crumb)
