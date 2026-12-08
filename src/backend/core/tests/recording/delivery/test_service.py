"""Tests for choosing, then carrying out, how a recording is delivered."""

# pylint: disable=redefined-outer-name,unused-argument

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

import pytest
from celery.exceptions import OperationalError as CeleryOperationalError
from celery.exceptions import Reject

from core import factories, models
from core.audit.testing import find_events
from core.recording.delivery import runner, service
from core.recording.delivery.authentication.base import (
    BaseAuthentication,
    Credential,
)
from core.recording.delivery.authentication.token_exchange import (
    TokenExchangeAuthentication,
)
from core.recording.delivery.backends.base import BaseBackend, DeliveryResult
from core.recording.delivery.exceptions import (
    DeliveryAuthenticationError,
    DeliveryTemporaryError,
)
from core.tests.conftest import drive_definition

pytestmark = pytest.mark.django_db

Status = models.RecordingDeliveryStatusChoices

TEST_MODULE = "core.tests.recording.delivery.test_service"


class RecordingBackend(BaseBackend):
    """A backend remembering what it was handed, and returning a set outcome."""

    calls = []
    outcome = None

    def deliver(self, delivery, file, credential):
        RecordingBackend.calls.append((delivery.pk, file, credential))
        if isinstance(RecordingBackend.outcome, Exception):
            raise RecordingBackend.outcome
        return RecordingBackend.outcome or DeliveryResult(destination_id="item")


class InlineBackend(RecordingBackend):
    """The same, delivering in the request."""

    inline = True


class RefreshingAuthentication(BaseAuthentication):
    """An authentication renewing the credential before each delivery."""

    def capture(self, request, *, session_key):
        return Credential({"token": "captured"})

    def resolve(self, credential):
        return Credential({"token": f"{credential.data['token']}-refreshed"})


@pytest.fixture(autouse=True)
def reset_backend():
    """Forget what the test backends were handed."""
    RecordingBackend.calls = []
    RecordingBackend.outcome = None


@pytest.fixture
def test_backends(settings, encryption_key):
    """Declare the test backends."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "queued": {"BACKEND": f"{TEST_MODULE}.RecordingBackend"},
        "inline": {"BACKEND": f"{TEST_MODULE}.InlineBackend"},
        "refreshing": {
            "BACKEND": f"{TEST_MODULE}.RecordingBackend",
            "AUTHENTICATION": {"BACKEND": f"{TEST_MODULE}.RefreshingAuthentication"},
        },
    }


def make_request(user):
    """Return a request of the user, whose session is empty."""
    return SimpleNamespace(user=user, session={})


# prepare


def test_prepare_transcript_is_not_delivered(drive_delivery):
    """An audio-only transcript ends up in Docs: it gets no delivery."""
    recording = factories.RecordingFactory(mode="transcript")

    assert service.prepare(make_request(factories.UserFactory()), recording) is None
    assert not models.RecordingDelivery.objects.exists()


def test_prepare_email():
    """By default, a video recording is delivered by email, needing no credential."""
    user = factories.UserFactory()
    recording = factories.RecordingFactory(mode="screen_recording")

    delivery = service.prepare(make_request(user), recording)

    delivery.refresh_from_db()
    assert delivery.recording == recording
    assert delivery.user == user
    assert delivery.backend == "email"
    assert delivery.status == Status.PENDING
    assert delivery.credential is None


def test_prepare_drive(drive_delivery):
    """The token of the session is kept, encrypted, with its expiration."""
    expires_at = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    recording = factories.RecordingFactory(mode="screen_recording")

    with mock.patch.object(
        TokenExchangeAuthentication,
        "capture",
        return_value=Credential({"token": "exchanged-token"}, expires_at),
    ) as capture:
        delivery = service.prepare(make_request(factories.UserFactory()), recording)

    capture.assert_called_once()
    assert capture.call_args.kwargs == {"session_key": "recording_delivery:drive"}
    delivery.refresh_from_db()
    assert delivery.backend == "drive"
    assert delivery.status == Status.PENDING
    assert delivery.credential and "exchanged-token" not in delivery.credential
    assert delivery.get_credential() == {"token": "exchanged-token"}
    assert delivery.credential_expires_at == expires_at


def test_prepare_drive_without_token_falls_back(drive_delivery, audit_events):
    """Without a token, the recording will be delivered by the fallback."""
    recording = factories.RecordingFactory(mode="screen_recording")

    delivery = service.prepare(make_request(factories.UserFactory()), recording)

    delivery.refresh_from_db()
    assert delivery.backend == "email"
    assert delivery.status == Status.PENDING
    assert "No token" in delivery.error
    assert delivery.credential is None

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "failure"
    assert event["event"]["reason"] == "authentication_failed"
    assert event["lasuite"]["details"]["backend"] == "drive"
    assert event["lasuite"]["details"]["fallback"] == "email"


def test_prepare_drive_without_token_no_fallback(
    drive_delivery, settings, audit_events
):
    """Without a token, nor a fallback, the recording will not be delivered."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": {**drive_definition(), "FALLBACK": ""}
    }
    recording = factories.RecordingFactory(mode="screen_recording")

    delivery = service.prepare(make_request(factories.UserFactory()), recording)

    delivery.refresh_from_db()
    assert delivery.backend == "drive"
    assert delivery.status == Status.FAILED
    assert "No token" in delivery.error
    assert delivery.credential is None

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "failure"
    assert event["event"]["reason"] == "authentication_failed"
    assert event["entity"]["target"]["id"] == str(recording.id)
    assert "fallback" not in event["lasuite"]["details"]


def test_prepare_drive_unusable_token(drive_delivery, settings):
    """The reason why the token of the session cannot be used is kept."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": {**drive_definition(), "FALLBACK": ""}
    }
    recording = factories.RecordingFactory(mode="screen_recording")

    with mock.patch.object(
        TokenExchangeAuthentication,
        "capture",
        side_effect=DeliveryAuthenticationError(
            "The token of the session has expired."
        ),
    ):
        delivery = service.prepare(make_request(factories.UserFactory()), recording)

    assert delivery.status == Status.FAILED
    assert delivery.error == "The token of the session has expired."


# on_login


def test_on_login_default_and_fallbacks_only(drive_delivery, settings):
    """Only the authentications of the default alias and its fallbacks run."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": drive_definition(),
        "other": {**drive_definition(), "FALLBACK": ""},
    }
    user = factories.UserFactory()
    request = make_request(user)

    with mock.patch.object(TokenExchangeAuthentication, "on_login") as on_login:
        service.on_login(request, user, "user-access-token")

    on_login.assert_called_once_with(
        request, user, "user-access-token", session_key="recording_delivery:drive"
    )


@pytest.mark.parametrize(
    "error", [DeliveryAuthenticationError("refused"), RuntimeError("boom")]
)
def test_on_login_never_raises(drive_delivery, error):
    """Not getting a credential is no reason not to log in."""
    user = factories.UserFactory()
    request = make_request(user)

    with mock.patch.object(TokenExchangeAuthentication, "on_login", side_effect=error):
        service.on_login(request, user, "user-access-token")

    assert request.session == {}


# dispatch


def test_dispatch_without_delivery_emails():
    """A recording started before deliveries existed is delivered by email."""
    recording = factories.RecordingFactory(mode="screen_recording", status="stopped")
    factories.UserRecordingAccessFactory(recording=recording)

    with mock.patch(
        "core.recording.delivery.backends.email.send_email.delay"
    ) as send_email:
        assert service.dispatch(recording) is True

    send_email.assert_called_once()
    delivery = models.RecordingDelivery.objects.get(recording=recording)
    assert delivery.backend == "email"
    assert delivery.user is None
    assert delivery.status == Status.DELIVERED


@mock.patch("core.recording.delivery.service.deliver_recording")
def test_dispatch_queues(mock_task, test_backends):
    """A pending delivery is handed over to a worker, once."""
    delivery = factories.RecordingDeliveryFactory(backend="queued")

    assert service.dispatch(delivery.recording) is True

    mock_task.delay.assert_called_once_with(str(delivery.pk))
    delivery.refresh_from_db()
    assert delivery.status == Status.IN_PROGRESS


@mock.patch("core.recording.delivery.service.deliver_recording")
def test_dispatch_inline(mock_task, test_backends, audit_events):
    """An inline backend delivers in the request."""
    delivery = factories.RecordingDeliveryFactory(backend="inline")

    assert service.dispatch(delivery.recording) is True

    mock_task.delay.assert_not_called()
    assert len(RecordingBackend.calls) == 1
    pk, file, credential = RecordingBackend.calls[0]
    assert pk == delivery.pk
    assert file.key == delivery.recording.key
    assert credential is None
    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert delivery.destination_id == "item"

    [event] = find_events(audit_events, "recording.delivery")
    assert event["lasuite"]["outcome"] == "success"


def test_dispatch_inline_temporary_error_fails(test_backends):
    """An inline backend is never tried again."""
    RecordingBackend.outcome = DeliveryTemporaryError("busy")
    delivery = factories.RecordingDeliveryFactory(backend="inline")

    with mock.patch("core.recording.delivery.service.deliver_recording") as mock_task:
        assert service.dispatch(delivery.recording) is False

    mock_task.apply_async.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.error == "busy"


@mock.patch("core.recording.delivery.service.deliver_recording")
def test_dispatch_failed(mock_task, test_backends):
    """A delivery that failed, e.g. for want of a credential, is not delivered."""
    delivery = factories.RecordingDeliveryFactory(
        backend="queued", status=Status.FAILED
    )

    assert service.dispatch(delivery.recording) is False

    mock_task.delay.assert_not_called()


@pytest.mark.parametrize(
    "status", [Status.IN_PROGRESS, Status.PARTIALLY_DELIVERED, Status.DELIVERED]
)
@mock.patch("core.recording.delivery.service.deliver_recording")
def test_dispatch_never_twice(mock_task, test_backends, status):
    """A delivery over, or in progress, is not delivered again."""
    delivery = factories.RecordingDeliveryFactory(backend="queued", status=status)

    assert service.dispatch(delivery.recording) is True

    mock_task.delay.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == status


@mock.patch("core.recording.delivery.service.deliver_recording")
def test_dispatch_broker_unavailable(mock_task, test_backends):
    """When the delivery cannot be queued, it stays pending with its credential."""
    mock_task.delay.side_effect = CeleryOperationalError("broker down")
    delivery = factories.RecordingDeliveryFactory(backend="queued")
    delivery.set_credential({"token": "exchanged-token"}, None)
    delivery.save()

    assert service.dispatch(delivery.recording) is False

    delivery.refresh_from_db()
    assert delivery.status == Status.PENDING
    assert delivery.get_credential() == {"token": "exchanged-token"}


def test_dispatch_undeclared_backend(test_backends, audit_events):
    """A delivery whose backend is no longer declared fails."""
    delivery = factories.RecordingDeliveryFactory(backend="gone")

    assert service.dispatch(delivery.recording) is False

    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert "'gone'" in delivery.error


NO_FILE = ["initiated", "failed_to_start", "aborted", "failed", "failed_to_stop"]


@pytest.mark.parametrize("recording_status", NO_FILE)
@mock.patch("core.recording.delivery.service.deliver_recording")
def test_dispatch_recording_without_file(mock_task, test_backends, recording_status):
    """The recording decides: one without a file is not delivered."""
    delivery = factories.RecordingDeliveryFactory(
        backend="queued", recording__status=recording_status
    )

    assert service.dispatch(delivery.recording) is False

    mock_task.delay.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.PENDING


@pytest.mark.parametrize("recording_status", NO_FILE)
def test_dispatch_recording_without_file_nor_delivery(recording_status):
    """A recording without a file gets no email delivery either."""
    recording = factories.RecordingFactory(
        mode="screen_recording", status=recording_status
    )

    assert service.dispatch(recording) is False

    assert not models.RecordingDelivery.objects.exists()


@pytest.mark.parametrize(
    ("current", "expected"), [(Status.IN_PROGRESS, True), (Status.FAILED, False)]
)
@mock.patch("core.recording.delivery.service.deliver_recording")
def test_dispatch_claimed_meanwhile(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    mock_task, test_backends, current, expected, caplog
):
    """A delivery read as pending, but claimed or abandoned meanwhile, is not
    delivered, and its current status is the one logged."""
    delivery = factories.RecordingDeliveryFactory(backend="queued")
    stale = models.RecordingDelivery.objects.get(pk=delivery.pk)
    models.RecordingDelivery.objects.filter(pk=delivery.pk).update(
        status=current, error="abandoned" if current == Status.FAILED else ""
    )

    with (
        mock.patch.object(service, "get_or_create_delivery", return_value=stale),
        caplog.at_level("INFO", logger="core.recording.delivery.service"),
    ):
        assert service.dispatch(delivery.recording) is expected

    mock_task.delay.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == current
    if current == Status.FAILED:
        assert "cannot be delivered: abandoned" in caplog.text
    else:
        assert "already in_progress" in caplog.text


# deliver


def test_deliver_saves_a_renewed_credential(test_backends):
    """A credential renewed by the authentication is saved before delivering."""
    delivery = factories.RecordingDeliveryFactory(
        backend="refreshing", status=Status.IN_PROGRESS
    )
    delivery.set_credential({"token": "captured"}, None)
    delivery.save()

    def check_saved(delivery_, file, credential):
        delivery_.refresh_from_db()
        assert delivery_.get_credential() == {"token": "captured-refreshed"}
        raise DeliveryTemporaryError("busy")

    RecordingBackend.outcome = None
    schedule_retry = mock.Mock()
    with mock.patch.object(RecordingBackend, "deliver", side_effect=check_saved):
        assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    schedule_retry.assert_called_once()

    delivery.refresh_from_db()
    assert delivery.status == Status.IN_PROGRESS
    assert delivery.get_credential() == {"token": "captured-refreshed"}


def test_deliver_file_dated_in_the_starter_timezone(test_backends):
    """The file is named after the room, dated in the starter's timezone."""
    delivery = factories.RecordingDeliveryFactory(
        backend="queued",
        status=Status.IN_PROGRESS,
        user__timezone="Europe/Paris",
        recording__room__name="Weekly",
    )
    models.Recording.objects.filter(pk=delivery.recording_id).update(
        created_at=datetime(2026, 11, 19, 9, 30, tzinfo=timezone.utc)
    )

    assert runner.deliver(str(delivery.pk)) is True

    assert len(RecordingBackend.calls) == 1
    _pk, file, _credential = RecordingBackend.calls[0]
    assert file.name == "weekly-2026-11-19-10-30.mp4"


@pytest.mark.parametrize("status", [Status.PENDING, Status.DELIVERED, Status.FAILED])
def test_deliver_only_in_progress(test_backends, status):
    """Only a delivery claimed by dispatch is delivered."""
    delivery = factories.RecordingDeliveryFactory(backend="queued", status=status)

    assert runner.deliver(str(delivery.pk)) is False

    assert not RecordingBackend.calls
    delivery.refresh_from_db()
    assert delivery.status == status


def test_deliver_unknown_delivery():
    """A delivery that does not exist is not delivered."""
    assert runner.deliver("8e5a7b1e-3a0c-4f63-b8a8-2f1f6f0c9d12") is False


def test_deliver_retry_cannot_be_queued(test_backends):
    """When another attempt cannot be queued, the delivery fails, rather than
    stay in progress forever."""
    RecordingBackend.outcome = DeliveryTemporaryError("busy")
    delivery = factories.RecordingDeliveryFactory(
        backend="queued", status=Status.IN_PROGRESS
    )

    schedule_retry = mock.Mock(side_effect=Reject(ConnectionError("broker down")))

    assert runner.deliver(str(delivery.pk), schedule_retry=schedule_retry) is False

    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.error == "broker down"


# redeliver


@pytest.mark.parametrize(
    "status", [Status.DELIVERED, Status.PARTIALLY_DELIVERED, Status.FAILED]
)
def test_redeliver_without_credential_needed(test_backends, status):
    """A delivery needing no credential can always be sent again."""
    delivery = factories.RecordingDeliveryFactory(
        backend="inline",
        status=status,
        error="previous",
        recording__status="notification_succeeded",
    )

    assert service.redeliver(delivery.recording) is True

    assert len(RecordingBackend.calls) == 1
    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED
    assert delivery.error == ""


def test_redeliver_credential_dropped(drive_delivery):
    """A delivery over has dropped its credential: it cannot be sent again."""
    delivery = factories.RecordingDeliveryFactory(
        backend="drive", status=Status.DELIVERED
    )

    with mock.patch("core.recording.delivery.service.deliver_recording") as mock_task:
        assert service.redeliver(delivery.recording) is False

    mock_task.delay.assert_not_called()
    delivery.refresh_from_db()
    assert delivery.status == Status.DELIVERED


@mock.patch("core.recording.delivery.service.deliver_recording")
def test_redeliver_failed_with_credential(mock_task, drive_delivery):
    """A delivery that failed with its credential left, e.g. when queued, is sent
    again."""
    delivery = factories.RecordingDeliveryFactory(backend="drive", status=Status.FAILED)
    delivery.set_credential({"token": "exchanged-token"}, None)
    delivery.save()

    assert service.redeliver(delivery.recording) is True

    mock_task.delay.assert_called_once_with(str(delivery.pk))


@mock.patch("core.recording.delivery.service.deliver_recording")
def test_redeliver_in_progress(mock_task, test_backends):
    """A delivery in progress is left alone."""
    delivery = factories.RecordingDeliveryFactory(
        backend="queued", status=Status.IN_PROGRESS
    )

    assert service.redeliver(delivery.recording) is True

    mock_task.delay.assert_not_called()


def test_redeliver_without_delivery():
    """A recording started before deliveries existed is delivered by email."""
    recording = factories.RecordingFactory(mode="screen_recording", status="stopped")
    factories.UserRecordingAccessFactory(recording=recording)

    with mock.patch("core.recording.delivery.backends.email.send_email.delay"):
        assert service.redeliver(recording) is True

    delivery = models.RecordingDelivery.objects.get(recording=recording)
    assert delivery.status == Status.DELIVERED


@pytest.mark.parametrize("recording_status", ["aborted", "failed"])
def test_redeliver_recording_without_file(test_backends, recording_status):
    """A resend from the admin never delivers a recording that failed."""
    delivery = factories.RecordingDeliveryFactory(
        backend="inline",
        status=Status.FAILED,
        error="The recording failed.",
        recording__status=recording_status,
    )

    assert service.redeliver(delivery.recording) is False

    assert not RecordingBackend.calls
    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.error == "The recording failed."


# abandon


def test_abandon_drops_the_credential(encryption_key):
    """A recording that will never be saved drops its credential, others may
    share it."""
    delivery = factories.RecordingDeliveryFactory()
    delivery.set_credential({"token": "exchanged-token"}, None)
    delivery.save()

    service.abandon(delivery.recording, "The recording failed.")

    delivery.refresh_from_db()
    assert delivery.status == Status.FAILED
    assert delivery.error == "The recording failed."
    assert delivery.credential is None


def test_abandon_without_delivery():
    """A recording without delivery has nothing to abandon."""
    recording = factories.RecordingFactory(mode="transcript")

    service.abandon(recording, "The recording failed.")

    assert not models.RecordingDelivery.objects.exists()


@pytest.mark.parametrize(
    "status", [Status.IN_PROGRESS, Status.DELIVERED, Status.FAILED]
)
def test_abandon_only_pending(status):
    """Only a delivery still waiting for its recording is abandoned."""
    delivery = factories.RecordingDeliveryFactory(status=status)

    service.abandon(delivery.recording, "The recording failed.")

    delivery.refresh_from_db()
    assert delivery.status == status
    assert delivery.error == ""
