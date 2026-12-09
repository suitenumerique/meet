"""Tests for delivering a finished recording to its starter's Drive."""

# pylint: disable=redefined-outer-name,unused-argument
# The task binds `self`, which pylint does not see through the `task` decorator.
# pylint: disable=no-value-for-parameter

import json
import re
from datetime import timedelta
from unittest import mock

from django.utils import timezone

import pytest
from celery.exceptions import Retry

from core import factories, models
from core.audit.testing import find_events
from core.recording.delivery import runner
from core.recording.delivery.backends.drive import DriveBackend
from core.recording.delivery.exceptions import DeliveryInvalidBackendError
from core.tasks.deliver_recording import deliver_recording
from core.tests.conftest import DRIVE_API as API
from core.tests.conftest import DRIVE_FRONTEND as FRONTEND
from core.tests.conftest import drive_definition

from meet.celery_app import app as celery_app

pytestmark = [
    pytest.mark.django_db,
    # Tests stopping halfway leave the calls of a full delivery unrequested
    pytest.mark.httpx2_mock(assert_all_responses_were_requested=False),
]

Status = models.RecordingDeliveryStatusChoices

S3_URL = "https://s3.example.com/recordings/recording.mp4"
# Drive's listing, whatever its query
LISTING = re.compile(rf"{re.escape(API)}/items/\?")
# Drive signs its AWS_S3_UPLOAD_ACL into the upload URL
POLICY_URL = (
    "https://storage.example.com/upload"
    "?X-Amz-SignedHeaders=content-length%3Bhost%3Bx-amz-acl&X-Amz-Signature=abc"
)
FOLDER_ID = "0b3c0ae4-91f9-4c47-a9fa-5d7a0c3f8f01"
FILE_ID = "8e5a7b1e-3a0c-4f63-b8a8-2f1f6f0c9d12"
# Opaque tokens shorter than 43 characters are refused by the client
EXCHANGED_TOKEN = "exchanged-token".ljust(43, "x")


@pytest.fixture(autouse=True)
def drive_settings(drive_delivery, settings):
    """Deliver recordings to Drive."""
    settings.RECORDING_DELIVERY_MAX_ATTEMPTS = 3


@pytest.fixture
def schedule_retry():
    """Stands for Celery's retry, which the task gives the runner."""
    return mock.Mock()


@pytest.fixture(autouse=True)
def mock_download_url():
    """Sign object storage URLs without an object storage."""
    with mock.patch(
        "core.recording.delivery.backends.base.utils.generate_download_s3_url",
        return_value=S3_URL,
    ) as mocked:
        yield mocked


@pytest.fixture
def delivery():
    """A recording being delivered: its starter, a room administrator, a member."""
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
        recording=recording, user=starter, backend="drive", status=Status.IN_PROGRESS
    )
    delivery.set_credential({"token": EXCHANGED_TOKEN}, None)
    delivery.save()
    return delivery


def mock_upload(  # noqa: PLR0913
    httpx2_mock,
    folder_exists=False,
    *,
    s3_status=200,
    s3_content=b"video",
    file_item=None,
    upload_status=200,
    complete_status=200,
):  # pylint: disable=too-many-arguments
    """Mock the object storage and Drive calls of an upload, successful unless
    told otherwise."""
    httpx2_mock.add_response(
        method="GET",
        url=S3_URL,
        status_code=s3_status,
        content=s3_content,
        headers={"Content-Length": str(len(s3_content)), "Content-Type": "video/mp4"},
    )
    httpx2_mock.add_response(
        method="GET",
        url=LISTING,
        json={
            "count": 1 if folder_exists else 0,
            "next": None,
            "results": [
                {
                    "id": FOLDER_ID,
                    "type": "folder",
                    "title": "Recordings",
                    "depth": 1,
                }
            ]
            if folder_exists
            else [],
        },
    )
    if not folder_exists:
        httpx2_mock.add_response(
            method="POST",
            url=f"{API}/items/",
            match_json={"type": "folder", "title": "Recordings"},
            json={"id": FOLDER_ID, "type": "folder", "depth": 1},
        )
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/{FOLDER_ID}/children/",
        json=file_item or {"id": FILE_ID, "policy": POLICY_URL},
    )
    httpx2_mock.add_response(method="PUT", url=POLICY_URL, status_code=upload_status)
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/{FILE_ID}/upload-ended/",
        status_code=complete_status,
        json={"id": FILE_ID},
    )


def mock_share(httpx2_mock, status=200):
    """Mock sharing the file in Drive."""
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/{FILE_ID}/batch-share/",
        status_code=status,
        json={"accesses_created": 1, "invitations_created": 0, "skipped": []},
    )


def calls_to(httpx2_mock, method, url):
    """Return the requests made with this method to this URL, ignoring the query."""
    return [
        request
        for request in httpx2_mock.get_requests(method=method)
        if str(request.url).split("?", maxsplit=1)[0] == url
    ]


@pytest.mark.parametrize(
    ("parameters", "error"),
    [
        ({"frontend_base_url": FRONTEND}, "api_base_url"),
        ({"api_base_url": API}, "frontend_base_url"),
        (
            {"api_base_url": API, "frontend_base_url": FRONTEND, "folder_name": ""},
            "folder_name",
        ),
    ],
)
def test_parameters_required(parameters, error):
    """Drive's URLs and a folder name are required."""
    with pytest.raises(DeliveryInvalidBackendError, match=error):
        DriveBackend(**parameters)


@pytest.mark.parametrize("name", ["share_batch_size", "api_timeout", "upload_timeout"])
@pytest.mark.parametrize("value", [0, -1])
def test_parameters_positive(name, value):
    """The batch size and the timeouts must be positive."""
    with pytest.raises(DeliveryInvalidBackendError, match=f"{name} must be positive"):
        DriveBackend(api_base_url=API, frontend_base_url=FRONTEND, **{name: value})


def test_deliver_timeouts(delivery, settings, httpx2_mock):
    """Drive's API and the upload each have their own timeout."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": drive_definition(api_timeout=7, upload_timeout=120)
    }
    mock_upload(httpx2_mock)
    mock_share(httpx2_mock)

    assert deliver_recording(str(delivery.pk)) is True

    timeouts = {
        (request.url.host, request.extensions["timeout"]["read"])
        for request in httpx2_mock.get_requests()
        if request.url.host != "s3.example.com"
    }
    assert timeouts == {("drive.example.com", 7), ("storage.example.com", 120)}


def test_deliver_success(delivery, audit_events, httpx2_mock):
    """The recording is streamed to a new folder, then shared."""
    mock_upload(httpx2_mock)
    mock_share(httpx2_mock)

    assert deliver_recording(str(delivery.pk)) is True

    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert delivery.destination_id == FILE_ID
    assert delivery.destination_url == f"{FRONTEND}/explorer/items/files/{FILE_ID}"
    assert delivery.credential is None
    assert delivery.credential_expires_at is None
    assert delivery.error == ""

    [create_file] = calls_to(httpx2_mock, "POST", f"{API}/items/{FOLDER_ID}/children/")
    body = json.loads(create_file.content)
    assert body["size"] == 5
    filename = body["filename"]
    assert filename.startswith("weekly-") and filename.endswith(".mp4")
    assert all(
        request.headers.get("Authorization") == f"Bearer {EXCHANGED_TOKEN}"
        for request in httpx2_mock.get_requests()
        if str(request.url).startswith(API)
    )
    [upload] = calls_to(httpx2_mock, "PUT", POLICY_URL.split("?", maxsplit=1)[0])
    assert upload.content == b"video"
    assert upload.headers["Content-Length"] == "5"
    assert upload.headers["x-amz-acl"] == "private"

    # Only the room administrator is shared with: not the starter, a member or a team
    [share] = calls_to(httpx2_mock, "POST", f"{API}/items/{FILE_ID}/batch-share/")
    assert json.loads(share.content) == {
        "rows": [{"email": "admin@example.com", "role": "owner"}],
    }

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "success"
    assert event["lasuite"]["details"]["backend"] == "drive"
    assert event["lasuite"]["details"]["destination_id"] == FILE_ID
    assert EXCHANGED_TOKEN not in str(audit_events)


def test_deliver_upload_acl_set(delivery, settings, httpx2_mock):
    """The configured ACL is the one sent."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": drive_definition(upload_acl="bucket-owner-full-control")
    }
    mock_upload(httpx2_mock)
    mock_share(httpx2_mock)

    assert deliver_recording(str(delivery.pk)) is True

    [upload] = calls_to(httpx2_mock, "PUT", POLICY_URL.split("?", maxsplit=1)[0])
    assert upload.headers["x-amz-acl"] == "bucket-owner-full-control"


@pytest.mark.parametrize("upload_acl", ["default", "", None])
def test_deliver_upload_acl_none(delivery, settings, upload_acl, httpx2_mock):
    """No ACL is sent when Drive signs none."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": drive_definition(upload_acl=upload_acl)
    }
    mock_upload(httpx2_mock)
    mock_share(httpx2_mock)

    assert deliver_recording(str(delivery.pk)) is True

    [upload] = calls_to(httpx2_mock, "PUT", POLICY_URL.split("?", maxsplit=1)[0])
    assert "x-amz-acl" not in upload.headers


def test_deliver_existing_folder(delivery, httpx2_mock):
    """The user's recordings folder is reused."""
    mock_upload(httpx2_mock, folder_exists=True)
    mock_share(httpx2_mock)

    assert deliver_recording(str(delivery.pk)) is True

    assert not calls_to(httpx2_mock, "POST", f"{API}/items/")


def test_deliver_no_one_to_share_with(delivery, httpx2_mock):
    """Without other owners, Drive is not asked to share."""
    models.RecordingAccess.objects.filter(user__email="admin@example.com").delete()
    mock_upload(httpx2_mock)

    assert deliver_recording(str(delivery.pk)) is True

    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert not calls_to(httpx2_mock, "POST", f"{API}/items/{FILE_ID}/batch-share/")


def test_deliver_already_shared(delivery, httpx2_mock):
    """If Drive skips emails for a valid reason, they count as shared."""
    mock_upload(httpx2_mock)
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/{FILE_ID}/batch-share/",
        json={
            "accesses_created": 0,
            "invitations_created": 0,
            "skipped": [{"email": "admin@example.com", "reason": "already_shared"}],
        },
    )

    assert deliver_recording(str(delivery.pk)) is True

    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert delivery.error == ""


def test_deliver_share_in_batches(delivery, settings, audit_events, httpx2_mock):
    """Owners are shared with in batches Drive accepts, a failed one only fails
    its emails."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": drive_definition(share_batch_size=2)
    }
    emails = ["owner-1@example.com", "owner-2@example.com"]
    for email in emails:
        factories.UserRecordingAccessFactory(
            recording=delivery.recording,
            user__email=email,
            role=models.RoleChoices.OWNER,
        )
    mock_upload(httpx2_mock)
    mock_share(httpx2_mock)
    mock_share(httpx2_mock, status=403)

    assert deliver_recording(str(delivery.pk)) is False

    first, second = calls_to(httpx2_mock, "POST", f"{API}/items/{FILE_ID}/batch-share/")
    assert [row["email"] for row in json.loads(first.content)["rows"]] == [
        "admin@example.com",
        "owner-1@example.com",
    ]
    assert [row["email"] for row in json.loads(second.content)["rows"]] == [
        "owner-2@example.com",
    ]

    delivery.refresh_from_db()
    assert delivery.status == Status.PARTIALLY_DELIVERED
    assert delivery.error == "Could not deliver to: owner-2@example.com"
    assert delivery.details == {"failures": ["owner-2@example.com"]}

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "success"
    assert event["lasuite"]["details"]["failures"] == 1


def test_deliver_share_failure(delivery, httpx2_mock):
    """A file that could not be shared with everyone is partially delivered."""
    mock_upload(httpx2_mock)
    mock_share(httpx2_mock, status=403)

    assert deliver_recording(str(delivery.pk)) is False

    delivery.refresh_from_db()
    assert delivery.status == Status.PARTIALLY_DELIVERED
    assert delivery.destination_id == FILE_ID
    assert delivery.error == "Could not deliver to: admin@example.com"
    assert delivery.credential is None


def test_deliver_temporary_failure_retries(delivery, schedule_retry, httpx2_mock):
    """An upload failing temporarily is tried again later, the incomplete file
    deleted."""
    mock_upload(httpx2_mock, upload_status=503)
    httpx2_mock.add_response(
        method="DELETE", url=f"{API}/items/{FILE_ID}/", status_code=204
    )

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_called_once_with(60)
    assert len(calls_to(httpx2_mock, "DELETE", f"{API}/items/{FILE_ID}/")) == 1
    delivery.refresh_from_db()
    assert delivery.status == Status.IN_PROGRESS
    assert delivery.get_credential() == {"token": EXCHANGED_TOKEN}
    assert "503" in delivery.error


@pytest.mark.parametrize("delete_status", [204, 404])
def test_deliver_unconfirmed_upload_deleted(
    delivery, schedule_retry, delete_status, httpx2_mock
):
    """An upload Drive does not confirm is tried again once the file is gone."""
    mock_upload(httpx2_mock, complete_status=504)
    httpx2_mock.add_response(
        method="DELETE", url=f"{API}/items/{FILE_ID}/", status_code=delete_status
    )

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_called_once_with(60)
    delivery.refresh_from_db()
    assert delivery.status == Status.IN_PROGRESS
    assert delivery.destination_id == ""


def test_deliver_unconfirmed_upload_not_deleted(
    delivery, audit_events, schedule_retry, httpx2_mock
):
    """An upload Drive does not confirm, whose file cannot be deleted, is not tried
    again: the file may be there already."""
    mock_upload(httpx2_mock, complete_status=504)
    httpx2_mock.add_response(
        method="DELETE", url=f"{API}/items/{FILE_ID}/", status_code=403
    )

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.PARTIALLY_DELIVERED
    assert delivery.destination_id == FILE_ID
    assert delivery.destination_url == f"{FRONTEND}/explorer/items/files/{FILE_ID}"
    assert delivery.credential is None
    assert "504" in delivery.error

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "failure"


def test_deliver_refused_upload_not_deleted(delivery, schedule_retry, httpx2_mock):
    """An upload Drive refuses to complete fails, deleted or not."""
    mock_upload(httpx2_mock, complete_status=400)
    httpx2_mock.add_response(
        method="DELETE", url=f"{API}/items/{FILE_ID}/", status_code=403
    )

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED


def test_deliver_incomplete_upload_not_deleted(delivery, schedule_retry, httpx2_mock):
    """An upload that failed is tried again, even if its file, which Drive does not
    make available, cannot be deleted."""
    mock_upload(httpx2_mock, upload_status=503)
    httpx2_mock.add_response(
        method="DELETE", url=f"{API}/items/{FILE_ID}/", status_code=403
    )

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_called_once_with(60)
    delivery.refresh_from_db()
    assert delivery.status == Status.IN_PROGRESS


def test_deliver_temporary_failure_last_attempt(
    delivery, audit_events, schedule_retry, httpx2_mock
):
    """After the last attempt, the delivery fails."""
    mock_upload(httpx2_mock, s3_status=503)

    assert runner.deliver(str(delivery.pk), 3, schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.credential is None

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "failure"
    assert event["event"]["reason"] == "internal_error"


def test_deliver_temporary_failure_credential_expiring(
    delivery, schedule_retry, httpx2_mock
):
    """No attempt is queued that the credential would not live to see."""
    delivery.credential_expires_at = timezone.now() + timedelta(seconds=30)
    delivery.save()
    mock_upload(httpx2_mock, s3_status=503)

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.credential is None


def test_deliver_temporary_failure_called_directly(delivery, httpx2_mock):
    """Called directly, as when Celery is off, the task does not try again."""
    mock_upload(httpx2_mock, s3_status=503)

    assert deliver_recording(str(delivery.pk)) is False

    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED


def test_deliver_recording_retries_with_celery():
    """On a worker, the task counts attempts and retries with Celery."""
    celery_task = celery_app.task(
        bind=True, max_retries=None, name="test.deliver_recording"
    )(deliver_recording.__wrapped__)

    def deliver(_delivery_id, _attempt, schedule_retry):
        schedule_retry(240)

    with (
        mock.patch.object(runner, "deliver", side_effect=deliver) as mock_deliver,
        mock.patch.object(celery_task, "retry", side_effect=Retry) as mock_retry,
    ):
        celery_task.apply(args=("delivery-id",), retries=2)

    mock_deliver.assert_called_once_with("delivery-id", 3, schedule_retry=mock.ANY)
    mock_retry.assert_called_once_with(countdown=240)


def test_deliver_recording_not_found(delivery, schedule_retry, httpx2_mock):
    """A recording missing from the object storage is not tried again."""
    mock_upload(httpx2_mock, s3_status=404)

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "(404)" in delivery.error


def test_deliver_empty_recording(delivery, audit_events, schedule_retry, httpx2_mock):
    """An empty recording is not sent to Drive."""
    mock_upload(httpx2_mock, s3_content=b"")

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    assert not calls_to(httpx2_mock, "POST", f"{API}/items/{FOLDER_ID}/children/")
    assert not calls_to(httpx2_mock, "PUT", POLICY_URL.split("?", maxsplit=1)[0])
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "empty" in delivery.error
    assert delivery.credential is None

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "failure"


def test_deliver_unexpected_error(delivery, audit_events, schedule_retry, httpx2_mock):
    """An unexpected error fails the delivery at once and drops the credential."""
    mock_upload(httpx2_mock, file_item={"policy": POLICY_URL})

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.credential is None

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "failure"


def test_deliver_unexpected_error_after_upload(
    delivery, audit_events, schedule_retry, httpx2_mock
):
    """A recording already in Drive is partially delivered when sharing it crashes,
    and not uploaded again."""
    mock_upload(httpx2_mock)

    with mock.patch.object(DriveBackend, "_share", side_effect=RuntimeError("boom")):
        assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.PARTIALLY_DELIVERED
    assert delivery.destination_id == FILE_ID
    assert delivery.destination_url == f"{FRONTEND}/explorer/items/files/{FILE_ID}"
    assert delivery.credential is None
    assert delivery.error == "Could not share the recording: boom"

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "failure"
    assert event["lasuite"]["details"]["destination_id"] == FILE_ID


def test_deliver_refused(delivery, audit_events, schedule_retry, httpx2_mock):
    """A refused token is not tried again, and audited as an authentication
    failure."""
    httpx2_mock.add_response(method="GET", url=LISTING, status_code=401)

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "401" in delivery.error

    [event] = find_events(audit_events, "recording.delivery")
    assert event["event"]["reason"] == "authentication_failed"


def test_deliver_unexpected_listing(delivery, schedule_retry, httpx2_mock):
    """A listing Drive's versioned API should not give fails the delivery for
    good, and creates no folder: the next delivery would make yet another."""
    httpx2_mock.add_response(
        method="GET",
        url=LISTING,
        json={"count": 1, "next": None, "results": [{"id": FOLDER_ID}]},
    )
    httpx2_mock.add_response(method="POST", url=f"{API}/items/", json={"id": FOLDER_ID})

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_not_called()
    assert not calls_to(httpx2_mock, "POST", f"{API}/items/")
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.error == "Drive listed an item without 'type'"


def test_deliver_expired_credential(delivery, audit_events, httpx2_mock):
    """A credential known to be expired is not even tried."""
    delivery.credential_expires_at = timezone.now() - timedelta(minutes=1)
    delivery.save()

    assert deliver_recording(str(delivery.pk)) is False

    assert not httpx2_mock.get_requests()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "expired" in delivery.error

    [event] = find_events(audit_events, "recording.delivery")
    assert event["event"]["reason"] == "authentication_failed"


def test_deliver_without_credential(delivery, httpx2_mock):
    """Without a credential, nothing is tried."""
    delivery.drop_credential()
    delivery.save()

    assert deliver_recording(str(delivery.pk)) is False

    assert not httpx2_mock.get_requests()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "No credential" in delivery.error
