"""
Test event notification.
"""

# pylint: disable=assignment-from-no-return,redefined-outer-name,unused-argument,protected-access

import datetime
import json
from unittest import mock

import pytest

from core import factories, models
from core.analytics import UserFeatureFlag
from core.audit.testing import find_events
from core.recording.event.notification import NotificationService

pytestmark = pytest.mark.django_db


@mock.patch.object(NotificationService, "_notify_summary_service", return_value=True)
def test_notify_external_services_transcript_mode(mock_notify_summary):
    """Test notification routing for transcript mode recordings."""

    service = NotificationService()

    recording = factories.RecordingFactory(mode=models.RecordingModeChoices.TRANSCRIPT)
    result = service.notify_external_services(recording)

    assert result is True
    mock_notify_summary.assert_called_once_with(recording)


@mock.patch("core.recording.delivery.service.dispatch", return_value=True)
def test_notify_external_services_screen_recording_mode(mock_dispatch):
    """A video recording is delivered by the backend chosen when it started."""

    service = NotificationService()

    recording = factories.RecordingFactory(
        mode=models.RecordingModeChoices.SCREEN_RECORDING
    )

    result = service.notify_external_services(recording)

    assert result is True
    mock_dispatch.assert_called_once_with(recording)


@mock.patch.object(NotificationService, "_notify_summary_service", return_value=True)
@mock.patch("core.recording.delivery.service.dispatch", return_value=True)
def test_notify_external_services_screen_recording_mode_with_transcribe(
    mock_dispatch, mock_notify_summary
):
    """A transcript with a video is transcribed, and its video delivered."""

    service = NotificationService()

    recording = factories.RecordingFactory(
        mode=models.RecordingModeChoices.SCREEN_RECORDING, options={"transcribe": True}
    )

    result = service.notify_external_services(recording)

    assert result is True
    mock_dispatch.assert_called_once_with(recording)
    mock_notify_summary.assert_called_once_with(recording)


@mock.patch("core.recording.delivery.service.dispatch", return_value=False)
def test_notify_external_services_delivery_failed(mock_dispatch):
    """A recording that cannot be delivered is not notified."""

    recording = factories.RecordingFactory(
        mode=models.RecordingModeChoices.SCREEN_RECORDING
    )

    assert NotificationService().notify_external_services(recording) is False


@mock.patch("core.recording.delivery.service.dispatch")
@mock.patch("core.recording.delivery.service.redeliver", return_value=True)
def test_notify_external_services_redeliver(mock_redeliver, mock_dispatch):
    """Sending a notification again delivers the recording again."""

    recording = factories.RecordingFactory(
        mode=models.RecordingModeChoices.SCREEN_RECORDING
    )

    assert (
        NotificationService().notify_external_services(recording, redeliver=True)
        is True
    )
    mock_redeliver.assert_called_once_with(recording)
    mock_dispatch.assert_not_called()


def test_notify_external_services_unknown_mode(caplog):
    """Test notification for unknown recording mode."""
    recording = factories.RecordingFactory()

    # Bypass validation
    recording.mode = "unknown"

    service = NotificationService()

    result = service.notify_external_services(recording)

    assert result is False
    assert f"Unknown recording mode unknown for recording {recording.id}" in caplog.text


@mock.patch("core.recording.event.notification.requests.post")
@mock.patch("core.recording.event.notification.generate_download_s3_url")
@mock.patch.object(
    NotificationService, "_get_recording_timestamps", new_callable=mock.AsyncMock
)
def test_notify_summary_service_post_args_with_metadata(
    mock_get_recording_timestamps,
    mock_generate_download_s3_url,
    mock_post,
    settings,
):
    """Test summary notification computed request args when metadata is enabled."""
    settings.SUMMARY_SERVICE_VERSION = 2
    settings.SUMMARY_SERVICE_ENDPOINT = "https://summary.test/api/v2/tasks"
    settings.SUMMARY_SERVICE_API_TOKEN = "summary-token"
    settings.RECORDING_DOWNLOAD_BASE_URL = "https://app.test/recordings"
    settings.SCREEN_RECORDING_BASE_URL = None
    settings.METADATA_COLLECTOR_ENABLED = True
    settings.METADATA_COLLECTOR_OUTPUT_FOLDER = "recordings-metadata"

    recording = factories.RecordingFactory(
        room__name="Engineering Sync",
        worker_id="egress-1",
        options={"collect_metadata": True, "language": "en-us"},
    )
    owner = factories.UserFactory(
        email="owner@test.com",
        sub="owner-sub",
        language="fr-fr",
        timezone="Europe/Paris",
    )
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER, user=owner
    )

    started_at = datetime.datetime(2026, 1, 2, 10, 30, tzinfo=datetime.timezone.utc)
    ended_at = datetime.datetime(2026, 1, 2, 11, 45, tzinfo=datetime.timezone.utc)
    mock_get_recording_timestamps.return_value = (started_at, ended_at)
    mock_generate_download_s3_url.side_effect = [
        "https://storage.test/metadata.json",
        "https://storage.test/recording.ogg",
    ]

    mock_response = mock.Mock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {"job_id": "job-42"}
    mock_post.return_value = mock_response

    result = NotificationService._notify_summary_service(recording)
    recording.refresh_from_db()

    assert result is True
    assert recording.external_process_id == "job-42"

    metadata_filename = (
        f"{settings.METADATA_COLLECTOR_OUTPUT_FOLDER}/{recording.id}-metadata.json"
    )
    expected_payload = {
        "user_sub": owner.sub,
        "user_email": owner.email,
        "cloud_storage_url": "https://storage.test/recording.ogg",
        "language": "en-us",
        "context_language": owner.language,
        "push_to_docs_config": {
            "user_email": owner.email,
            "title": 'Réunion "Engineering Sync" du 2026-01-02 à 11:30',
            "download_link": f"{settings.RECORDING_DOWNLOAD_BASE_URL}/{recording.id}",
            "auto_create_summary": False,
            "form_link": None,
        },
        "metadata": {
            "cloud_storage_url": "https://storage.test/metadata.json",
            "started_at": started_at.isoformat(),
            "ended_at": ended_at.isoformat(),
        },
    }
    expected_headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer summary-token",
    }
    mock_post.assert_called_once_with(
        "https://summary.test/api/v2/tasks",
        json=expected_payload,
        headers=expected_headers,
        timeout=30,
    )
    assert mock_generate_download_s3_url.call_args_list == [
        mock.call(metadata_filename, expires_in=60 * 60 * 24, override_domain=False),
        mock.call(recording.key, expires_in=60 * 60 * 24, override_domain=False),
    ]
    mock_get_recording_timestamps.assert_awaited_once_with("egress-1")


@mock.patch("core.recording.event.notification.requests.post")
@mock.patch("core.recording.event.notification.generate_download_s3_url")
@mock.patch.object(
    NotificationService, "_get_recording_timestamps", new_callable=mock.AsyncMock
)
@pytest.mark.parametrize("auto_create_summary_enabled", [False, True])
def test_notify_summary_service_post_args_without_metadata(
    mock_get_recording_timestamps,
    mock_generate_download_s3_url,
    mock_post,
    auto_create_summary_enabled,
    settings,
):
    """Test summary notification computed request args when metadata is not available."""
    settings.SUMMARY_SERVICE_VERSION = 2
    settings.SUMMARY_SERVICE_ENDPOINT = "https://summary.test/api/v2/tasks"
    settings.SUMMARY_SERVICE_API_TOKEN = "summary-token"
    settings.RECORDING_DOWNLOAD_BASE_URL = "https://app.test/recordings"
    settings.SCREEN_RECORDING_BASE_URL = None
    settings.METADATA_COLLECTOR_ENABLED = False

    recording = factories.RecordingFactory(room__name="Daily")
    owner = factories.UserFactory(
        email="owner@test.com",
        sub="owner-sub",
        language="en-us",
        timezone="UTC",
    )
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER, user=owner
    )

    mock_get_recording_timestamps.return_value = (None, None)
    mock_generate_download_s3_url.return_value = "https://storage.test/recording.mp4"

    mock_response = mock.Mock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {"job_id": "job-51"}
    mock_post.return_value = mock_response

    with mock.patch(
        "core.recording.event.notification.is_user_feature_flag_enabled",
        return_value=auto_create_summary_enabled,
    ) as mock_is_feature_flag_enabled:
        result = NotificationService._notify_summary_service(recording)

    assert result is True
    expected_payload = {
        "user_sub": owner.sub,
        "user_email": owner.email,
        "cloud_storage_url": "https://storage.test/recording.mp4",
        "language": "en",
        "context_language": owner.language,
        "push_to_docs_config": {
            "user_email": owner.email,
            "title": "Transcription",
            "download_link": f"{settings.RECORDING_DOWNLOAD_BASE_URL}/{recording.id}",
            "auto_create_summary": auto_create_summary_enabled,
            "form_link": None,
        },
        "metadata": None,
    }
    expected_headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer summary-token",
    }
    mock_post.assert_called_once_with(
        "https://summary.test/api/v2/tasks",
        json=expected_payload,
        headers=expected_headers,
        timeout=30,
    )
    mock_generate_download_s3_url.assert_called_once_with(
        recording.key, expires_in=60 * 60 * 24, override_domain=False
    )
    mock_get_recording_timestamps.assert_awaited_once_with(recording.worker_id)
    mock_is_feature_flag_enabled.assert_called_once_with(
        owner, UserFeatureFlag.TRANSCRIPT_SUMMARY_ENABLED
    )


@mock.patch("core.recording.event.notification.requests.post")
@mock.patch("core.recording.event.notification.generate_download_s3_url")
@mock.patch.object(
    NotificationService, "_get_recording_timestamps", new_callable=mock.AsyncMock
)
def test_notify_summary_service_v2_payload_json_serializable_without_timestamps(
    mock_get_recording_timestamps,
    mock_generate_download_s3_url,
    mock_post,
    settings,
):
    """Regression test for a non-JSON-serializable payload when timestamps are missing.

    When the LiveKit egress can no longer be found, ``_get_recording_timestamps``
    returns ``(None, None)`` and ``_generate_title`` falls back to its default
    title. That default must be a real ``str``: it used to return a lazy
    ``gettext_lazy`` proxy, which ``json.dumps`` cannot serialize, so the real
    ``requests.post(json=payload)`` call crashed in production with
    ``TypeError: Object of type __proxy__ is not JSON serializable``.
    """
    settings.SUMMARY_SERVICE_VERSION = 2
    settings.SUMMARY_SERVICE_ENDPOINT = "https://summary.test/api/v2/tasks"
    settings.SUMMARY_SERVICE_API_TOKEN = "summary-token"
    settings.RECORDING_DOWNLOAD_BASE_URL = "https://app.test/recordings"
    settings.SCREEN_RECORDING_BASE_URL = None
    settings.METADATA_COLLECTOR_ENABLED = False

    recording = factories.RecordingFactory(room__name="Daily")
    owner = factories.UserFactory(
        email="owner@test.com",
        sub="owner-sub",
        language="fr-fr",
        timezone="Europe/Paris",
    )
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER, user=owner
    )

    # Egress timestamps unavailable -> default-title branch in _generate_title.
    mock_get_recording_timestamps.return_value = (None, None)
    mock_generate_download_s3_url.return_value = "https://storage.test/recording.mp4"

    mock_response = mock.Mock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {"job_id": "job-77"}
    mock_post.return_value = mock_response

    result = NotificationService._notify_summary_service(recording)

    assert result is True

    payload = mock_post.call_args.kwargs["json"]
    title = payload["push_to_docs_config"]["title"]

    # The title must be a plain ``str``, not a lazy translation proxy...
    assert isinstance(title, str)
    # ...so the payload serializes exactly the way ``requests`` serializes it.
    json.dumps(payload)


def test_summary_recipient_is_oldest_access():
    """With several accesses, the summary goes to the oldest one."""
    recording = factories.RecordingFactory()
    oldest = factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER
    )
    for _ in range(2):
        factories.UserRecordingAccessFactory(
            recording=recording, role=models.RoleChoices.OWNER
        )

    assert NotificationService._get_summary_recipient(recording) == oldest.user


def test_summary_recipient_is_member_starter():
    """A starter holding a MEMBER access still receives the summary."""
    recording = factories.RecordingFactory()
    starter = factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.MEMBER
    )
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER
    )

    assert NotificationService._get_summary_recipient(recording) == starter.user


def test_summary_recipient_none_without_access():
    """No access: nobody to send the summary to."""
    recording = factories.RecordingFactory()

    assert NotificationService._get_summary_recipient(recording) is None


@pytest.mark.parametrize("summary_requested", [True, False])
@mock.patch("core.recording.event.notification.requests.post")
@mock.patch("core.recording.event.notification.generate_download_s3_url")
@mock.patch.object(
    NotificationService, "_get_recording_timestamps", new_callable=mock.AsyncMock
)
def test_notify_summary_service_is_audited(  # noqa: PLR0913, PLR0917
    mock_get_recording_timestamps,
    mock_generate_download_s3_url,
    mock_post,
    summary_requested,
    settings,
    audit_events,
):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    """Sending a recording to be transcribed says whether a summary is asked for."""
    settings.SUMMARY_SERVICE_VERSION = 2
    settings.SUMMARY_SERVICE_ENDPOINT = "https://summary.test/api/v2/tasks"
    settings.SUMMARY_SERVICE_API_TOKEN = "summary-token"
    settings.METADATA_COLLECTOR_ENABLED = False

    recording = factories.RecordingFactory(mode="transcript")
    factories.UserRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER
    )
    mock_get_recording_timestamps.return_value = (None, None)
    mock_generate_download_s3_url.return_value = "https://storage.test/recording.ogg"
    mock_post.return_value.json.return_value = {"job_id": "job-7"}

    with mock.patch(
        "core.recording.event.notification.is_user_feature_flag_enabled",
        return_value=summary_requested,
    ):
        assert NotificationService._notify_summary_service(recording) is True

    [event] = find_events(audit_events, "recording.transcript.request")

    assert event["lasuite"]["outcome"] == "success"
    assert event["lasuite"]["actor"] == {"type": "system"}
    assert event["entity"]["target"]["id"] == str(recording.id)
    assert event["service"]["target"] == {"name": "summary"}
    assert event["lasuite"]["details"] == {
        "job_id": "job-7",
        "summary_requested": summary_requested,
    }


def test_notify_summary_service_failure_is_audited(settings, audit_events):
    """A recording the summary service never received is a failure."""
    settings.SUMMARY_SERVICE_VERSION = 2
    settings.SUMMARY_SERVICE_ENDPOINT = None

    recording = factories.RecordingFactory(mode="transcript")

    assert NotificationService._notify_summary_service(recording) is False

    [event] = find_events(audit_events, "recording.transcript.request")

    assert event["lasuite"]["outcome"] == "failure"
    assert event["entity"]["target"]["id"] == str(recording.id)
