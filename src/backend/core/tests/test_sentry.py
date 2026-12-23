"""Tests for the redaction of the events sent to Sentry."""

import json
from unittest import mock

import pytest
import requests
import sentry_sdk
from sentry_sdk.transport import Transport

from core import factories
from core.recording.event import notification

from meet import settings as meet_settings
from meet.sentry import redact_signatures

SIGNATURE = "0123456789abcdef"
PRESIGNED_URL = (
    "https://storage.example.com/recording.mp4"
    f"?X-Amz-Expires=60&X-Amz-Signature={SIGNATURE}"
)


@pytest.fixture(name="sentry_events")
def fixture_sentry_events(monkeypatch):
    """Capture the events of a Sentry client configured as our settings do."""

    sdk = mock.Mock()
    monkeypatch.setattr(meet_settings, "sentry_sdk", sdk)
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
        (
            "PUT https://s3/a?X-Amz-Signature=abc&X-Amz-Expires=60 failed",
            "PUT https://s3/a?X-Amz-Signature=[redacted]&X-Amz-Expires=60 failed",
        ),
        ("https://s3/a?Signature=a%2Fb%3D", "https://s3/a?Signature=[redacted]"),
        (
            "<Request('PUT', 'https://s3/a?X-Amz-Signature=abc')>",
            "<Request('PUT', 'https://s3/a?X-Amz-Signature=[redacted]')>",
        ),
        (
            {"a": [{"b": ("x-amz-signature=abc", 1)}], "c": None},
            {"a": [{"b": ["x-amz-signature=[redacted]", 1]}], "c": None},
        ),
        ("https://s3/a?page=2", "https://s3/a?page=2"),
    ],
)
def test_sentry_redact_signatures(value, expected):
    """Only signatures should be redacted."""
    assert redact_signatures(value) == expected


@pytest.mark.django_db
def test_sentry_summary_service_failure(sentry_events, settings):
    """The download URL should not leak when the summary service is unreachable."""

    settings.SUMMARY_SERVICE_VERSION = 2
    settings.SUMMARY_SERVICE_ENDPOINT = "https://summary.example.com/tasks"
    settings.SUMMARY_SERVICE_API_TOKEN = "token"
    recording = factories.RecordingFactory(room__name="Room")
    factories.UserRecordingAccessFactory(recording=recording, role="owner")

    with (
        mock.patch.object(
            notification, "generate_download_s3_url", return_value=PRESIGNED_URL
        ),
        mock.patch.object(
            notification.NotificationService,
            "_get_recording_timestamps",
            new=mock.AsyncMock(return_value=(None, None)),
        ),
        mock.patch.object(
            notification.requests, "post", side_effect=requests.ConnectionError
        ),
        # Stands for Sentry's logging integration
        mock.patch.object(
            notification.logger,
            "exception",
            side_effect=lambda *args: sentry_sdk.capture_exception(),
        ),
    ):
        # pylint: disable-next=protected-access
        assert not notification.NotificationService._notify_summary_service(recording)

    (event,) = sentry_events
    payload = json.dumps(event)
    assert "X-Amz-Signature=[redacted]" in payload
    assert SIGNATURE not in payload


def test_sentry_transaction(sentry_events):
    """Presigned URLs should be redacted from transactions as well."""

    with sentry_sdk.start_transaction(name="upload"):
        with sentry_sdk.start_span(op="http.client", name=f"PUT {PRESIGNED_URL}"):
            pass

    (event,) = sentry_events
    assert event["type"] == "transaction"
    payload = json.dumps(event)
    assert "X-Amz-Signature=[redacted]" in payload
    assert SIGNATURE not in payload
