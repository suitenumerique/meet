"""Tests for the redaction of the events sent to Sentry."""

import json
import socket
from datetime import UTC, datetime
from unittest import mock

import pytest
import requests
import sentry_sdk
from sentry_sdk.transport import Transport

from core import factories
from core.recording.event import notification

from meet import sentry as meet_sentry
from meet import settings as meet_settings

SIGNATURE = "0123456789abcdef"
PRESIGNED_URL = (
    "https://storage.example.com/recording.mp4"
    f"?X-Amz-Expires=60&X-Amz-Signature={SIGNATURE}"
)


@pytest.fixture(name="sentry_events")
def fixture_sentry_events(monkeypatch):
    """Capture the events of a Sentry client configured as our settings do."""

    sdk = mock.Mock()
    monkeypatch.setattr(meet_sentry, "sentry_sdk", sdk)
    monkeypatch.setattr(
        meet_settings.Test, "SENTRY_DSN", "https://key@sentry.example.com/1"
    )
    meet_settings.Test.post_setup()

    events = []

    class MemoryTransport(Transport):
        """Keep the events instead of sending them."""

        def capture_envelope(self, envelope):
            """Store the payload of each item of the envelope."""
            events.extend(
                json.loads(item.payload.get_bytes()) for item in envelope.items
            )

    # Integrations patch libraries for the whole process: leave them out.
    options = {
        **sdk.init.call_args.kwargs,
        "integrations": [],
        "default_integrations": False,
        "auto_enabling_integrations": False,
        "traces_sample_rate": 1.0,
        "transport": MemoryTransport,
    }

    with sentry_sdk.isolation_scope(), sentry_sdk.new_scope() as scope:
        scope.set_client(sentry_sdk.Client(**options))
        yield events


@pytest.mark.parametrize(
    "value, expected",
    [
        # Full URLs lose their credentials, query and fragment
        (
            "PUT https://s3/a?X-Amz-Signature=abc&X-Amz-Expires=60 failed",
            "PUT https://s3/a?[redacted] failed",
        ),
        ("https://user:password@s3/a#fragment", "https://s3/a"),
        (
            "<Request('PUT', 'https://s3/a?X-Amz-Signature=abc')>",
            "<Request('PUT', 'https://s3/a?[redacted]')>",
        ),
        # URLs without a host only lose their signature
        (
            "exceeded with url: /a?X-Amz-Signature=abc&X-Amz-Expires=60 (Caused by",
            "exceeded with url: /a?X-Amz-Signature=[redacted]&X-Amz-Expires=60 (Caused by",
        ),
        ("/a?Signature=a%2Fb%3D", "/a?Signature=[redacted]"),
        # Nested values
        (
            {"a": [{"b": ("x-amz-signature=abc", 1)}], "c": None},
            {"a": [{"b": ["x-amz-signature=[redacted]", 1]}], "c": None},
        ),
        # Nothing to redact
        ("https://s3/a", "https://s3/a"),
        ("/a?page=2", "/a?page=2"),
    ],
)
def test_sentry_scrub_strings(value, expected):
    """Sensitive parts of URLs should be redacted, wherever they are."""
    # pylint: disable-next=protected-access
    assert meet_sentry._scrub_strings(value) == expected


@pytest.mark.parametrize("name", meet_sentry.SENSITIVE_DATA_DENYLIST)
def test_sentry_denylist(sentry_events, name):
    """Denylisted names should be redacted from local variables, even if nested."""

    frame_vars = {name: "secret", "nested": [{name: "secret"}], "other": "kept"}
    sentry_sdk.capture_event(
        {"exception": {"values": [{"stacktrace": {"frames": [{"vars": frame_vars}]}}]}}
    )

    (event,) = sentry_events
    (exception,) = event["exception"]["values"]
    (frame,) = exception["stacktrace"]["frames"]
    assert frame["vars"] == {
        name: "[Filtered]",
        "nested": [{name: "[Filtered]"}],
        "other": "kept",
    }


def test_sentry_connection_error(sentry_events):
    """The signature should not leak when the storage is unreachable."""

    # Requests only includes the path and query of the URL in this error
    path = PRESIGNED_URL.removeprefix("https://storage.example.com")
    try:
        raise requests.ConnectionError(f"Max retries exceeded with url: {path}")
    except requests.ConnectionError:
        sentry_sdk.capture_exception()

    (event,) = sentry_events
    (exception,) = event["exception"]["values"]
    assert exception["value"] == (
        "Max retries exceeded with url: "
        "/recording.mp4?X-Amz-Expires=60&X-Amz-Signature=[redacted]"
    )
    assert SIGNATURE not in json.dumps(event)


@pytest.mark.django_db
@mock.patch.object(
    notification, "generate_download_s3_url", new=mock.Mock(return_value=PRESIGNED_URL)
)
@mock.patch.object(
    notification.NotificationService,
    "_get_recording_timestamps",
    new=mock.AsyncMock(return_value=(datetime(2026, 1, 1, tzinfo=UTC), None)),
)
# Fail below requests and urllib3, whose frames hold the serialized request body
@mock.patch(
    "socket.getaddrinfo",
    new=mock.Mock(side_effect=socket.gaierror(socket.EAI_NONAME, "DNS failure")),
)
@mock.patch.object(
    notification.logger, "exception", new=lambda *args: sentry_sdk.capture_exception()
)
def test_sentry_summary_service_failure(sentry_events, settings):
    """The payload should not leak when the summary service is unreachable."""

    settings.SUMMARY_SERVICE_VERSION = 2
    settings.SUMMARY_SERVICE_ENDPOINT = "https://summary.example.com/tasks"
    settings.SUMMARY_SERVICE_API_TOKEN = "token"
    recording = factories.RecordingFactory(room__name="Secret room")
    factories.UserRecordingAccessFactory(
        recording=recording, role="owner", user__sub="secret-sub"
    )

    # pylint: disable-next=protected-access
    assert not notification.NotificationService._notify_summary_service(recording)

    (event,) = sentry_events
    # Chained exceptions are listed from the root cause to the one we caught
    exceptions = event["exception"]["values"]
    assert exceptions[0]["type"] == "gaierror"
    assert exceptions[-1]["type"] == "ConnectionError"
    serialized_event = json.dumps(event)
    assert SIGNATURE not in serialized_event
    # Only the denylist redacts the rest of the payload
    assert "Secret room" not in serialized_event
    assert "secret-sub" not in serialized_event


def test_sentry_transaction(sentry_events):
    """Presigned URLs should be redacted from transactions as well."""

    with sentry_sdk.start_transaction(name="upload"):
        with sentry_sdk.start_span(op="http.client", name=f"PUT {PRESIGNED_URL}"):
            pass

    (event,) = sentry_events
    assert event["type"] == "transaction"
    (span,) = event["spans"]
    assert span["description"] == (
        "PUT https://storage.example.com/recording.mp4?[redacted]"
    )
    assert SIGNATURE not in json.dumps(event)
