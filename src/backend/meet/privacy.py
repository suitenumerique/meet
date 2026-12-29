"""Privacy helpers for observability."""

from urllib.parse import urlsplit, urlunsplit


def redact_url(url):
    """Keep an HTTP URL's scheme, host, and path while masking sensitive parts.

    NB: duplicated from meet/src/summary/summary/core/privacy.py
    """
    if not isinstance(url, str):
        return "[redacted]"
    # Remove query and fragment before parsing, including for malformed URLs.
    base, has_query, _ = url.partition("#")[0].partition("?")
    try:
        parts = urlsplit(base)
    except ValueError:
        return "[redacted]"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "[redacted]"
    authority = parts.netloc.rsplit("@", 1)[-1]
    redacted = urlunsplit(parts._replace(netloc=authority))
    return redacted + ("?[redacted]" if has_query else "")
