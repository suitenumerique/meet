"""Tests for the task pushing a finished recording to its starter's Drive."""

# pylint: disable=redefined-outer-name,unused-argument

import json
from datetime import timedelta
from unittest import mock

from django.utils import timezone

import pytest
import responses

from core import factories, models
from core.audit.testing import find_events
from core.tasks.push_recording import push_recording_to_drive

pytestmark = pytest.mark.django_db

Status = models.RecordingDeliveryStatusChoices

API = "https://drive.example.com/external_api/v1.0"
FRONTEND = "https://drive.example.com"
S3_URL = "https://s3.example.com/recordings/recording.mp4"
POLICY_URL = "https://storage.example.com/upload?X-Amz-Signature=abc"
FOLDER_ID = "0b3c0ae4-91f9-4c47-a9fa-5d7a0c3f8f01"
FILE_ID = "8e5a7b1e-3a0c-4f63-b8a8-2f1f6f0c9d12"
# Opaque tokens shorter than 43 characters are refused by the client
EXCHANGED_TOKEN = "exchanged-token".ljust(43, "x")


@pytest.fixture(autouse=True)
def drive_settings(settings, encryption_key):
    """Push recordings to Drive."""
    settings.RECORDING_STORAGE_METHOD = "drive"
    settings.RECORDING_DRIVE_FOLDER_NAME = "Visio-Recordings"
    settings.RECORDING_DRIVE_PUSH_MAX_ATTEMPTS = 3
    settings.DRIVE_API_BASE_URL = API
    settings.DRIVE_FRONTEND_BASE_URL = FRONTEND
    settings.DRIVE_UPLOAD_STORAGE_NETLOC = None


@pytest.fixture(autouse=True)
def mock_download_url():
    """Sign object storage URLs without an object storage."""
    with mock.patch(
        "core.recording.delivery.drive.utils.generate_download_s3_url",
        return_value=S3_URL,
    ) as mocked:
        yield mocked


@pytest.fixture
def delivery():
    """A recording being pushed: its starter, a room administrator, a member."""
    starter = factories.UserFactory(email="starter@example.com", language="fr-fr")
    recording = factories.RecordingFactory(
        mode="screen_recording",
        status="notification_succeeded",
        room__name="Weekly",
        room__slug="weekly",
    )
    factories.UserRecordingAccessFactory(
        recording=recording, user=starter, role=models.RoleChoices.OWNER
    )
    factories.UserRecordingAccessFactory(
        recording=recording,
        user__email="admin@example.com",
        role=models.RoleChoices.OWNER,
    )
    factories.UserRecordingAccessFactory(
        recording=recording,
        user__email="member@example.com",
        role=models.RoleChoices.MEMBER,
    )
    factories.TeamRecordingAccessFactory(
        recording=recording, role=models.RoleChoices.OWNER
    )

    delivery = factories.RecordingDeliveryFactory(
        recording=recording, user=starter, status=Status.PUSHING
    )
    delivery.set_token(EXCHANGED_TOKEN, None)
    delivery.save()
    return delivery


def mock_upload(folder_exists=False):
    """Mock the object storage and Drive calls of a successful upload."""
    responses.get(
        S3_URL,
        body=b"video",
        headers={"Content-Length": "5"},
        content_type="video/mp4",
    )
    responses.get(
        f"{API}/items/",
        json={
            "count": 1 if folder_exists else 0,
            "results": [
                {
                    "id": FOLDER_ID,
                    "type": "folder",
                    "title": "Visio-Recordings",
                    "depth": 1,
                }
            ]
            if folder_exists
            else [],
        },
    )
    if not folder_exists:
        responses.post(
            f"{API}/items/",
            match=[
                responses.matchers.json_params_matcher(
                    {"type": "folder", "title": "Visio-Recordings"}
                )
            ],
            json={"id": FOLDER_ID, "type": "folder", "depth": 1},
        )
    responses.post(
        f"{API}/items/{FOLDER_ID}/children/",
        json={"id": FILE_ID, "policy": POLICY_URL},
    )
    responses.put(POLICY_URL)
    responses.post(f"{API}/items/{FILE_ID}/upload-ended/", json={"id": FILE_ID})


def mock_share(status=200):
    """Mock sharing the file in Drive."""
    responses.post(
        f"{API}/items/{FILE_ID}/batch-share/",
        status=status,
        json={"accesses_created": 1, "invitations_created": 0, "skipped": []},
    )


def calls_to(method, url):
    """Return the calls made with this method to this URL, ignoring the query."""
    return [
        call
        for call in responses.calls
        if call.request.method == method and call.request.url.split("?")[0] == url
    ]


@responses.activate
def test_push_to_drive_success(delivery, audit_events):
    """The recording is streamed to a new folder, then shared."""
    mock_upload()
    mock_share()

    assert push_recording_to_drive(str(delivery.recording_id)) is True

    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert str(delivery.drive_item_id) == FILE_ID
    assert delivery.token is None
    assert delivery.error == ""
    assert delivery.drive_url == f"{FRONTEND}/explorer/items/files/{FILE_ID}"

    [create_file] = calls_to("POST", f"{API}/items/{FOLDER_ID}/children/")
    body = json.loads(create_file.request.body)
    assert body["size"] == 5
    filename = body["filename"]
    assert filename.startswith("weekly-") and filename.endswith(".mp4")
    assert all(
        call.request.headers.get("Authorization") == f"Bearer {EXCHANGED_TOKEN}"
        for call in responses.calls
        if call.request.url.startswith(API)
    )
    [upload] = calls_to("PUT", POLICY_URL.split("?", maxsplit=1)[0])
    assert upload.request.headers["Content-Length"] == "5"

    # Only the room administrator is shared with: not the starter, a member or a team
    [share] = calls_to("POST", f"{API}/items/{FILE_ID}/batch-share/")
    assert json.loads(share.request.body) == {
        "rows": [{"email": "admin@example.com", "role": "owner"}],
    }

    [event] = find_events(audit_events, "recording.drive.push")
    assert event["lasuite"]["outcome"] == "success"
    assert event["lasuite"]["details"]["drive_item_id"] == FILE_ID
    assert EXCHANGED_TOKEN not in str(audit_events)


@responses.activate
def test_push_to_drive_existing_folder(delivery):
    """The user's recordings folder is reused."""
    mock_upload(folder_exists=True)
    mock_share()

    assert push_recording_to_drive(str(delivery.recording_id)) is True

    assert not calls_to("POST", f"{API}/items/")


@responses.activate
def test_push_to_drive_no_one_to_share_with(delivery):
    """Without other owners, Drive is not asked to share."""
    models.RecordingAccess.objects.filter(user__email="admin@example.com").delete()
    mock_upload()

    assert push_recording_to_drive(str(delivery.recording_id)) is True

    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert not calls_to("POST", f"{API}/items/{FILE_ID}/batch-share/")


@responses.activate
def test_push_to_drive_already_shared(delivery):
    """If Drive skips emails for a valid reason, they count as shared."""
    mock_upload()
    responses.post(
        f"{API}/items/{FILE_ID}/batch-share/",
        json={
            "accesses_created": 0,
            "invitations_created": 0,
            "skipped": [{"email": "admin@example.com", "reason": "already_shared"}],
        },
    )

    assert push_recording_to_drive(str(delivery.recording_id)) is True

    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert delivery.error == ""


@responses.activate
def test_push_to_drive_share_in_batches(delivery, settings):
    """Owners are shared with in batches Drive accepts, a failed one only fails its emails."""
    settings.LASUITE_DRIVE_BATCH_SHARE_MAX_ROWS = 2
    emails = ["owner-1@example.com", "owner-2@example.com"]
    for email in emails:
        factories.UserRecordingAccessFactory(
            recording=delivery.recording,
            user__email=email,
            role=models.RoleChoices.OWNER,
        )
    mock_upload()
    mock_share()
    mock_share(status=403)

    assert push_recording_to_drive(str(delivery.recording_id)) is True

    first, second = calls_to("POST", f"{API}/items/{FILE_ID}/batch-share/")
    assert [row["email"] for row in json.loads(first.request.body)["rows"]] == [
        "admin@example.com",
        "owner-1@example.com",
    ]
    assert [row["email"] for row in json.loads(second.request.body)["rows"]] == [
        "owner-2@example.com",
    ]

    delivery.refresh_from_db()
    assert delivery.status == Status.UPLOADED
    assert delivery.error == "Could not share with: owner-2@example.com"


@responses.activate
def test_push_to_drive_share_failure(delivery):
    """A file that could not be shared with everyone stays uploaded."""
    mock_upload()
    mock_share(status=403)

    assert push_recording_to_drive(str(delivery.recording_id)) is True

    delivery.refresh_from_db()
    assert delivery.status == Status.UPLOADED
    assert delivery.error == "Could not share with: admin@example.com"
    assert delivery.token is None


@responses.activate
def test_push_to_drive_failure_retries(delivery):
    """A failed push is tried again later, the incomplete file deleted."""
    mock_upload()
    responses.replace(responses.PUT, POLICY_URL, status=503)
    responses.delete(f"{API}/items/{FILE_ID}/", status=204)

    with mock.patch.object(push_recording_to_drive, "apply_async") as apply_async:
        assert push_recording_to_drive(str(delivery.recording_id)) is False

    apply_async.assert_called_once_with(
        args=(str(delivery.recording_id),), kwargs={"attempt": 2}, countdown=60
    )
    assert len(calls_to("DELETE", f"{API}/items/{FILE_ID}/")) == 1
    delivery.refresh_from_db()
    assert delivery.status == Status.PUSHING
    assert delivery.get_token() == EXCHANGED_TOKEN
    assert "503" in delivery.error


@responses.activate
def test_push_to_drive_failure_last_attempt(delivery, audit_events):
    """After the last attempt, the push fails."""
    mock_upload()
    responses.replace(responses.GET, S3_URL, status=503)

    with mock.patch.object(push_recording_to_drive, "apply_async") as apply_async:
        assert push_recording_to_drive(str(delivery.recording_id), attempt=3) is False

    apply_async.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.token is None

    [event] = find_events(audit_events, "recording.drive.push")
    assert event["lasuite"]["outcome"] == "failure"
    assert event["event"]["reason"] == "internal_error"


@responses.activate
def test_push_to_drive_empty_recording(delivery, audit_events):
    """An empty recording is not sent to Drive."""
    mock_upload()
    responses.replace(responses.GET, S3_URL, body=b"", headers={"Content-Length": "0"})

    with mock.patch.object(push_recording_to_drive, "apply_async") as apply_async:
        assert push_recording_to_drive(str(delivery.recording_id), attempt=3) is False

    apply_async.assert_not_called()
    assert not calls_to("POST", f"{API}/items/{FOLDER_ID}/children/")
    assert not calls_to("PUT", POLICY_URL.split("?", maxsplit=1)[0])
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "empty" in delivery.error
    assert delivery.token is None

    [event] = find_events(audit_events, "recording.drive.push")
    assert event["lasuite"]["outcome"] == "failure"


@responses.activate
def test_push_to_drive_unexpected_error(delivery, audit_events):
    """An unexpected error fails the push at once and drops the token."""
    mock_upload()
    responses.replace(
        responses.POST,
        f"{API}/items/{FOLDER_ID}/children/",
        json={"policy": POLICY_URL},
    )

    with mock.patch.object(push_recording_to_drive, "apply_async") as apply_async:
        assert push_recording_to_drive(str(delivery.recording_id)) is False

    apply_async.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.token is None

    [event] = find_events(audit_events, "recording.drive.push")
    assert event["lasuite"]["outcome"] == "failure"


@responses.activate
def test_push_to_drive_unexpected_error_after_upload(delivery):
    """A recording already in Drive stays uploaded when sharing it crashes."""
    mock_upload()

    with mock.patch(
        "core.recording.delivery.drive.share", side_effect=RuntimeError("boom")
    ):
        assert push_recording_to_drive(str(delivery.recording_id)) is False

    delivery.refresh_from_db()
    assert delivery.status == Status.UPLOADED
    assert str(delivery.drive_item_id) == FILE_ID
    assert delivery.token is None
    assert delivery.error == "boom"


@responses.activate
def test_push_to_drive_refused(delivery, audit_events):
    """A refused token is audited as an authentication failure."""
    responses.get(f"{API}/items/", status=401)

    with mock.patch.object(push_recording_to_drive, "apply_async") as apply_async:
        assert push_recording_to_drive(str(delivery.recording_id), attempt=3) is False

    apply_async.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "401" in delivery.error

    [event] = find_events(audit_events, "recording.drive.push")
    assert event["event"]["reason"] == "authentication_failed"


@responses.activate
def test_push_to_drive_expired_token(delivery):
    """A token known to be expired is not even tried."""
    delivery.token_expires_at = timezone.now() - timedelta(minutes=1)
    delivery.save()

    assert push_recording_to_drive(str(delivery.recording_id)) is False

    assert not responses.calls
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "expired" in delivery.error


@responses.activate
@pytest.mark.parametrize("status", [Status.PENDING, Status.DELIVERED, Status.FAILED])
def test_push_to_drive_not_pushing(delivery, status):
    """Only a delivery handed over to the worker is pushed."""
    delivery.status = status
    delivery.save()

    assert push_recording_to_drive(str(delivery.recording_id)) is False

    assert not responses.calls
    delivery.refresh_from_db()
    assert delivery.status == status


def test_push_to_drive_no_delivery():
    """A recording without delivery cannot be pushed."""
    recording = factories.RecordingFactory()

    assert push_recording_to_drive(str(recording.id)) is False


@responses.activate
def test_push_to_drive_drops_token(delivery):
    """The token is dropped once the recording is in Drive, others may share it."""
    mock_upload()
    mock_share()

    assert push_recording_to_drive(str(delivery.recording_id)) is True

    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert delivery.token is None
    assert delivery.token_expires_at is None
