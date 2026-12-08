"""Tests for the backend leaving recordings in the object storage, and emailing a link."""

# pylint: disable=redefined-outer-name,unused-argument

import datetime
import json
import smtplib
from unittest import mock

from django.contrib.sites.models import Site

import pytest
from celery.exceptions import OperationalError as CeleryOperationalError

from core import factories, models
from core.recording.delivery.backends.email import EmailBackend
from core.recording.delivery.exceptions import DeliveryError

pytestmark = pytest.mark.django_db


@pytest.fixture
def mocked_current_site():
    """Mocks the Site.objects.get_current()to return a controlled predefined domain."""

    site_mock = mock.Mock()
    site_mock.domain = "test-domain.com"

    with mock.patch.object(
        Site.objects, "get_current", return_value=site_mock
    ) as patched:
        yield patched


def deliver(recording):
    """Deliver a recording by email."""
    delivery = factories.RecordingDeliveryFactory(recording=recording)
    return EmailBackend().deliver(delivery, file=None, credential=None)


# pylint: disable=too-many-locals
def test_deliver_success(mocked_current_site, settings):
    """Every user with access to the recording is emailed."""
    settings.EMAIL_BRAND_NAME = "ACME"
    settings.EMAIL_SUPPORT_EMAIL = "support@acme.com"
    settings.EMAIL_LOGO_IMG = "https://acme.com/logo"
    settings.SCREEN_RECORDING_BASE_URL = "https://acme.com/recordings"
    settings.RECORDING_DOWNLOAD_BASE_URL = None
    settings.EMAIL_FROM = "notifications@acme.com"

    recording = factories.RecordingFactory(room__name="Conference Room A")

    # Fix recording test to avoid flaky tests
    recording.created_at = datetime.datetime(2023, 5, 15, 14, 30, 0)

    french_user = factories.UserFactory(
        email="franc@test.com", language="fr-fr", timezone="Europe/Paris"
    )
    dutch_user = factories.UserFactory(
        email="berry@test.com", language="nl-nl", timezone="Europe/Amsterdam"
    )
    english_user = factories.UserFactory(
        email="john@test.com", language="en-us", timezone="America/Phoenix"
    )

    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER, user=french_user
    )
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER, user=dutch_user
    )
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER, user=english_user
    )

    # Members (e.g. a starter with no privileged room role) are notified too
    member = factories.UserFactory(email="member@test.com", language="en-us")
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.MEMBER, user=member
    )

    with mock.patch("core.tasks.mail.send_mail") as mock_send_mail:
        result = deliver(recording)

        assert not result.failures
        assert result.destination_url == f"https://acme.com/recordings/{recording.id}"
        assert mock_send_mail.call_count == 4

        call_args_list = mock_send_mail.call_args_list

        base_content = [
            "ACME",  # Brand name
            "support@acme.com",  # Support email
            "https://acme.com/logo",  # Logo URL
            f"https://acme.com/recordings/{recording.id}",  # Recording link
            "Conference Room A",  # Room name
        ]

        # First call verification
        subject1, body1, sender1, recipients1 = call_args_list[0][0]
        assert subject1 == "Votre enregistrement est prêt"

        # Verify email contains expected content
        personalized_content1 = [
            *base_content,
            "2023-05-15",  # Formatted date
            "16:30",  # Formatted time
            "Votre enregistrement est prêt !",  # Intro
        ]
        for content in personalized_content1:
            assert content in body1

        assert recipients1 == ["franc@test.com"]
        assert sender1 == "notifications@acme.com"

        # Second call verification
        subject2, body2, sender2, recipients2 = call_args_list[1][0]
        assert subject2 == "Je opname is klaar"

        # Verify second email content (if needed)
        personalized_content2 = [
            *base_content,
            "2023-05-15",  # Formatted date
            "16:30",  # Formatted time
            "Je opname is klaar!",  # Intro
        ]
        for content in personalized_content2:
            assert content in body2

        assert recipients2 == ["berry@test.com"]
        assert sender2 == "notifications@acme.com"

        # Third call verification
        subject3, body3, sender3, recipients3 = call_args_list[2][0]
        assert subject3 == "Your recording is ready"

        # Verify second email content (if needed)
        personalized_content3 = [
            *base_content,
            "Conference Room A",  # Room name
            "2023-05-15",  # Formatted date
            "07:30",  # Formatted time
            "Your recording is ready!",  # Intro
        ]
        for content in personalized_content3:
            assert content in body3

        assert recipients3 == ["john@test.com"]
        assert sender3 == "notifications@acme.com"

        _, _, _, recipients4 = call_args_list[3][0]
        assert recipients4 == ["member@test.com"]


def test_deliver_no_owners(mocked_current_site):
    """A recording nobody has access to cannot be delivered."""

    # Recording with no access
    recording = factories.RecordingFactory()

    with pytest.raises(
        DeliveryError, match=f"No owner found for recording {recording.id}"
    ):
        deliver(recording)


def test_deliver_smtp_exception(mocked_current_site, caplog):
    """When no email can be sent, the delivery fails."""

    recording = factories.RecordingFactory(room__name="Conference Room A")
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER
    )
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER
    )

    with mock.patch(
        "core.tasks.mail.send_mail",
        side_effect=smtplib.SMTPException("SMTP Error"),
    ) as mock_send_mail:
        with pytest.raises(DeliveryError, match="No email could be sent"):
            deliver(recording)

        assert mock_send_mail.call_count == 2
        assert "notification could not be sent:" in caplog.text


def test_deliver_queues_generic_task(settings):
    """One generic send_email task is queued per owner, with serializable args."""
    settings.RECORDING_DOWNLOAD_BASE_URL = "https://acme.com/recordings"
    settings.RECORDING_EXPIRATION_DAYS = 7

    recording = factories.RecordingFactory(room__name="Conference Room A")
    recording.created_at = datetime.datetime(
        2023, 5, 15, 14, 30, 0, tzinfo=datetime.timezone.utc
    )
    user = factories.UserFactory(
        email="franc@test.com", language="fr-fr", timezone="Europe/Paris"
    )
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER, user=user
    )

    with mock.patch(
        "core.recording.delivery.backends.email.send_email.delay"
    ) as mock_delay:
        result = deliver(recording)

    assert not result.failures
    mock_delay.assert_called_once_with(
        template="screen_recording",
        subject="Your recording is ready",
        recipients=["franc@test.com"],
        language="fr-fr",
        context={
            "room_name": "Conference Room A",
            "recording_expiration_days": 7,
            "link": f"https://acme.com/recordings/{recording.id}",
            "recording_date": "2023-05-15",
            "recording_time": "16:30",
        },
    )
    # Celery's JSON serializer must accept every argument
    json.dumps(mock_delay.call_args.kwargs)


def test_deliver_broker_unavailable(caplog):
    """A broker outage is reported as a failure without crashing the caller."""
    recording = factories.RecordingFactory()
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER
    )

    with (
        mock.patch(
            "core.recording.delivery.backends.email.send_email.delay",
            side_effect=CeleryOperationalError("broker down"),
        ),
        pytest.raises(DeliveryError, match="No email could be sent"),
    ):
        deliver(recording)

    assert "notification could not be sent: broker down" in caplog.text


def test_deliver_partially(settings):
    """An email that cannot be queued is reported, the others are sent."""
    recording = factories.RecordingFactory()
    for email in ("first@example.com", "second@example.com"):
        factories.UserRecordingAccessFactory(
            recording=recording, role=models.RoleChoices.OWNER, user__email=email
        )

    with mock.patch(
        "core.recording.delivery.backends.email.send_email.delay",
        side_effect=[None, CeleryOperationalError("broker down")],
    ):
        result = deliver(recording)

    assert result.failures == ["second@example.com"]


def test_is_inline():
    """Emails are queued in the request: no task, no other attempt."""
    assert EmailBackend.inline is True
