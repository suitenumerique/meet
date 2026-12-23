"""Hooks redacting the events sent to Sentry."""

import re

# The signature of a presigned S3 URL, V4 or V2: whoever holds it can use the URL.
SIGNATURE_PATTERN = re.compile(r"((?:X-Amz-)?Signature=)[^&\s\"'<>]+", re.IGNORECASE)


def redact_signatures(value):
    """Return `value` with the signatures of presigned URLs redacted, recursively."""

    if isinstance(value, str):
        return SIGNATURE_PATTERN.sub(r"\1[redacted]", value)
    if isinstance(value, dict):
        return {key: redact_signatures(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_signatures(item) for item in value]
    return value


def before_send(event, _hint):
    """Redact presigned URLs wherever they are in an event.

    The event scrubber only matches the names of variables and keys. It misses the
    URLs held by the local variables of HTTP libraries, or within longer strings.
    """

    return redact_signatures(event)
