"""Choose how a recording is delivered when it starts, carry it out when it ends.

With `runner`, the only code that writes a delivery: the fallback, and the
claiming of a delivery live here, whatever the backend. A backend is chosen by
alias in two places only: `prepare()`, from the instance default, then
`delivery_backends.get()`, from the delivery.

Only video recordings are concerned: an audio-only transcript ends up in Docs,
through the summary service. A video recording without a delivery, started
before deliveries existed, is delivered by email.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from celery.exceptions import OperationalError as CeleryOperationalError

from core import models
from core.recording.delivery import runner
from core.recording.delivery.exceptions import (
    DeliveryAuthenticationError,
    DeliveryError,
    DeliveryInvalidBackendError,
)
from core.recording.delivery.handler import EMAIL_ALIAS, delivery_backends
from core.tasks.deliver_recording import deliver_recording

logger = logging.getLogger(__name__)

Status = models.RecordingDeliveryStatusChoices

# Statuses a delivery may be sent again from.
OVER = (Status.DELIVERED, Status.PARTIALLY_DELIVERED, Status.FAILED)


def get_session_key(alias: str) -> str:
    """Where the authentication of an alias keeps what it needs in the session."""
    return f"recording_delivery:{alias}"


def is_delivered(recording: models.Recording) -> bool:
    """Tell whether a recording is made available through a delivery."""
    return recording.mode == models.RecordingModeChoices.SCREEN_RECORDING


def has_file(recording: models.Recording) -> bool:
    """Tell whether the file of a recording is in storage, or about to be.

    The recording alone decides whether it can be delivered: when it fails, its
    delivery stays pending, with a credential that nothing uses.
    """
    return recording.is_savable() or recording.is_saved


def on_login(request, user, access_token: str | None) -> None:
    """Let the authentications a user may need act on their fresh access token.

    Only those of the default alias and its fallbacks: at most one Menshen
    exchange per login with the shipped backends. Never raises: the user logs in
    even if their recordings cannot be delivered.
    """

    try:
        entries = list(
            delivery_backends.chain(settings.RECORDING_DELIVERY_DEFAULT_BACKEND)
        )
    except DeliveryInvalidBackendError:
        logger.exception("Recording delivery is misconfigured")
        return

    for entry in entries:
        try:
            entry.authentication.on_login(
                request, user, access_token, session_key=get_session_key(entry.alias)
            )
        except DeliveryError as exc:
            logger.warning(
                "No credential for %s at the login of user %s: %s",
                entry.alias,
                user.pk,
                exc,
            )
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception(
                "Error getting a credential for %s at the login of user %s",
                entry.alias,
                user.pk,
            )


def prepare(request, recording: models.Recording) -> models.RecordingDelivery | None:
    """Pick how a recording that starts will be delivered, and get what it needs.

    The backend is the instance default. Without the credential its
    authentication needs, the recording still starts: it will be delivered by
    its FALLBACK, or not at all.
    """

    if not is_delivered(recording):
        return None

    delivery = models.RecordingDelivery(recording=recording, user=request.user)

    for entry in delivery_backends.chain(settings.RECORDING_DELIVERY_DEFAULT_BACKEND):
        delivery.backend = entry.alias
        try:
            credential = entry.authentication.capture(
                request, session_key=get_session_key(entry.alias)
            )
        except DeliveryAuthenticationError as exc:
            logger.warning(
                "No credential to deliver recording %s with %s: %s",
                recording.id,
                entry.alias,
                exc,
            )
            delivery.error = str(exc)
            runner.audit_delivery(
                delivery, error=exc, system=False, fallback=entry.fallback
            )
            continue

        if credential is not None:
            delivery.set_credential(credential.data, credential.expires_at)
        break
    else:
        # No fallback left: the last alias tried stays, already failed.
        delivery.status = Status.FAILED

    delivery.save()
    return delivery


def get_or_create_delivery(recording: models.Recording) -> models.RecordingDelivery:
    """Return the delivery of a video recording, by email if it has none."""

    delivery, _created = models.RecordingDelivery.objects.get_or_create(
        recording=recording, defaults={"backend": EMAIL_ALIAS}
    )
    return delivery


def report_unclaimed(delivery: models.RecordingDelivery) -> bool:
    """Log why a delivery that was not pending is not delivered.

    Returns whether it is delivered, or on its way, as `dispatch` does.
    """

    # What was read before claiming it may be stale: another dispatch may have
    # claimed it meanwhile or failed it.
    delivery.refresh_from_db()
    if delivery.status == Status.FAILED:
        logger.warning(
            "Recording %s cannot be delivered: %s",
            delivery.recording_id,
            delivery.error,
        )
        return False

    logger.info(
        "Recording %s is already %s, not delivering it again",
        delivery.recording_id,
        delivery.status,
    )
    return True


def claim(delivery: models.RecordingDelivery) -> bool:
    """Set a delivery in progress, unless another dispatch did already.

    One in progress for too long was interrupted, e.g. its worker was killed:
    nothing else would ever end it, so it can be claimed again.
    """

    now = timezone.now()
    stuck_since = now - timedelta(
        seconds=settings.RECORDING_DELIVERY_STUCK_AFTER_SECONDS
    )
    claimed = models.RecordingDelivery.objects.filter(
        Q(status=Status.PENDING)
        | Q(status=Status.IN_PROGRESS, updated_at__lt=stuck_since),
        pk=delivery.pk,
    ).update(status=Status.IN_PROGRESS, updated_at=now)

    return bool(claimed)


def dispatch(recording: models.Recording) -> bool:
    """Deliver a finished video recording, by the backend chosen when it started.

    Inline backends deliver in the request, others in a worker.

    Returns whether the recording is delivered, or on its way.
    """

    if not has_file(recording):
        logger.warning(
            "Recording %s is %s, it cannot be delivered", recording.id, recording.status
        )
        return False

    delivery = get_or_create_delivery(recording)

    # Avoid dual deliveries due to concurrent dispatch requests
    if not claim(delivery):
        return report_unclaimed(delivery)

    delivery.status = Status.IN_PROGRESS

    try:
        entry = delivery_backends.get(delivery.backend)
    except DeliveryInvalidBackendError as exc:
        runner.fail(delivery, exc)
        return False

    if entry.backend.inline:
        return runner.deliver(str(delivery.pk))

    try:
        deliver_recording.delay(str(delivery.pk))
    except CeleryOperationalError:
        logger.exception(
            "Could not schedule the delivery of recording %s", recording.id
        )
        # Keep the credential: sending the notification again tries again
        models.RecordingDelivery.objects.filter(pk=delivery.pk).update(
            status=Status.PENDING, updated_at=timezone.now()
        )
        return False

    # When Celery is off, the delivery is over already, and may have failed
    delivery.refresh_from_db(fields=["status"])
    return delivery.status != Status.FAILED


def redeliver(recording: models.Recording) -> bool:
    """Deliver a finished video recording again, e.g. from the admin.

    A delivery that is over is sent again when its backend needs no credential,
    or it still has one. Once a Drive delivery is over, its token is dropped:
    sending it again would upload the file twice anyway.

    Only a saved recording: before, its file may not be complete, and delivering
    it would leave nothing to deliver when it ends.
    """

    if not recording.is_saved:
        logger.warning(
            "Recording %s is %s, it cannot be delivered again",
            recording.id,
            recording.status,
        )
        return False

    try:
        delivery = recording.delivery
    except models.RecordingDelivery.DoesNotExist:
        return dispatch(recording)

    if delivery.status in OVER:
        try:
            entry = delivery_backends.get(delivery.backend)
        except DeliveryInvalidBackendError as exc:
            logger.warning(
                "Recording %s cannot be delivered again: %s", recording.id, exc
            )
            return False

        if entry.authentication.requires_credential and not delivery.credential:
            logger.warning(
                "Recording %s cannot be delivered again with %s: no credential left",
                recording.id,
                delivery.backend,
            )
            return False

        delivery.status = Status.PENDING
        delivery.error = ""
        delivery.save()

    return dispatch(recording)
