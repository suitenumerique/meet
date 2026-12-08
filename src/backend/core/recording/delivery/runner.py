"""Carry out a delivery, and save its outcome: whatever the backend, once.

Statuses, retries, the credential lifecycle and the audit log of a delivery that
runs live here. `service` claims a delivery, then runs it here, in the request
for an inline backend, else through the `deliver_recording` task.
"""

import logging
from collections.abc import Callable
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from celery.exceptions import Reject

from core import audit, auditing, models
from core.recording.delivery.authentication.base import Credential
from core.recording.delivery.backends.base import DeliveryResult, RecordingFile
from core.recording.delivery.exceptions import (
    DeliveryAuthenticationError,
    DeliveryError,
    DeliveryTemporaryError,
)
from core.recording.delivery.handler import DeliveryEntry, delivery_backends

logger = logging.getLogger(__name__)

Status = models.RecordingDeliveryStatusChoices

# Delay before the second attempt, in seconds, doubled at each attempt.
RETRY_BASE_DELAY = 60

# Queue another attempt, in that many seconds. It may raise to stop the current
# one, as Celery's Retry does, or raise Reject if it cannot queue it.
ScheduleRetry = Callable[[int], None]


def audit_delivery(
    delivery: models.RecordingDelivery, *, error=None, system=True, **details
) -> None:
    """Record the outcome of a delivery, or why it will not happen."""

    outcome = audit.Outcome.SUCCESS
    reason = None
    if error is not None:
        outcome = audit.Outcome.FAILURE
        reason = (
            audit.Reason.AUTHENTICATION_FAILED
            if isinstance(error, DeliveryAuthenticationError)
            else audit.Reason.INTERNAL_ERROR
        )

    actor = {"actor": None, "actor_type": audit.ActorType.SYSTEM} if system else {}
    audit.log(
        auditing.RECORDING_DELIVERY,
        target=delivery.recording,
        target_service=delivery.backend,
        outcome=outcome,
        reason=reason,
        error=str(error) if error is not None else None,
        backend=delivery.backend,
        **actor,
        **details,
    )


def build_file(delivery: models.RecordingDelivery) -> RecordingFile:
    """Return the recording file, named after its room, dated in the starter's
    timezone."""

    recording = delivery.recording
    created_at = recording.created_at
    if delivery.user is not None:
        created_at = created_at.astimezone(delivery.user.timezone)

    return RecordingFile(
        name=f"{recording.room.slug}-{created_at:%Y-%m-%d-%H-%M}.{recording.extension}",
        key=recording.key,
    )


def resolve_credential(
    entry: DeliveryEntry, delivery: models.RecordingDelivery
) -> Credential | None:
    """Return the credential to deliver with, saving it if the authentication
    renewed it.

    Raises:
        DeliveryAuthenticationError: none is left, or it has expired.
    """

    data = delivery.get_credential()
    credential = (
        Credential(data, delivery.credential_expires_at) if data is not None else None
    )

    if entry.authentication.requires_credential:
        if credential is None:
            raise DeliveryAuthenticationError("No credential left to deliver with.")
        if credential.is_expired:
            raise DeliveryAuthenticationError("The credential has expired.")

    resolved = entry.authentication.resolve(credential)
    if resolved != credential:
        delivery.set_credential(
            resolved.data if resolved else None,
            resolved.expires_at if resolved else None,
        )
        delivery.save(
            update_fields=["credential", "credential_expires_at", "updated_at"]
        )

    return resolved


def deliver(
    delivery_id: str, attempt: int = 1, *, schedule_retry: ScheduleRetry | None = None
) -> bool:
    """Carry out a delivery claimed by `dispatch`.

    A DeliveryTemporaryError is tried again later with `schedule_retry`, see
    `retry`. Without `schedule_retry`, e.g. for an inline backend, it fails.

    Returns whether the recording reached all its users.
    """

    try:
        delivery = models.RecordingDelivery.objects.select_related(
            "recording__room", "user"
        ).get(pk=delivery_id)
    except models.RecordingDelivery.DoesNotExist:
        logger.error("Delivery %s does not exist", delivery_id)
        return False

    if delivery.status != Status.IN_PROGRESS:
        logger.info(
            "Delivery of recording %s is %s, nothing to do",
            delivery.recording_id,
            delivery.status,
        )
        return False

    return attempt_delivery(delivery, attempt, schedule_retry)


def attempt_delivery(
    delivery: models.RecordingDelivery,
    attempt: int,
    schedule_retry: ScheduleRetry | None,
) -> bool:
    """Run the backend of a delivery once, and save the outcome."""

    try:
        entry = delivery_backends.get(delivery.backend)
        credential = resolve_credential(entry, delivery)
        result = entry.backend.deliver(delivery, build_file(delivery), credential)
    except DeliveryTemporaryError as exc:
        retry(delivery, exc, attempt, schedule_retry)
        return False
    except DeliveryError as exc:
        fail(delivery, exc)
        return False
    except Exception as exc:  # pylint: disable=broad-exception-caught
        # Not worth trying again, but the delivery must not stay IN_PROGRESS:
        # nothing would ever deliver it again nor drop its credential.
        logger.exception(
            "Unexpected error delivering recording %s", delivery.recording_id
        )
        fail(delivery, exc)
        return False

    complete(delivery, result)
    return not result.failures


def retry(
    delivery: models.RecordingDelivery,
    error: Exception,
    attempt: int,
    schedule_retry: ScheduleRetry | None,
) -> None:
    """Queue another attempt at a delivery, later, or fail it if none is left.

    None is left without `schedule_retry`, after RECORDING_DELIVERY_MAX_ATTEMPTS
    attempts, or when the credential will have expired by the next one.
    """

    delay = RETRY_BASE_DELAY * 2 ** (attempt - 1)
    if (
        schedule_retry is None
        or attempt >= settings.RECORDING_DELIVERY_MAX_ATTEMPTS
        or delivery.credential_expires_before(timezone.now() + timedelta(seconds=delay))
    ):
        fail(delivery, error)
        return

    logger.warning(
        "Delivery of recording %s with %s failed (attempt %d), trying again in %ds: %s",
        delivery.recording_id,
        delivery.backend,
        attempt,
        delay,
        error,
    )
    delivery.error = str(error)
    delivery.save(update_fields=["error", "updated_at"])

    try:
        schedule_retry(delay)
    except Reject as exc:
        # The broker is unreachable: nothing would ever deliver it again.
        fail(delivery, exc.reason)


def save_result(delivery: models.RecordingDelivery, result: DeliveryResult) -> None:
    """Keep what the backend reports on the delivery, without saving."""

    delivery.destination_id = result.destination_id
    delivery.destination_url = result.destination_url
    delivery.details = dict(result.details)
    if result.failures:
        delivery.details["failures"] = list(result.failures)


def complete(delivery: models.RecordingDelivery, result: DeliveryResult) -> None:
    """Save a delivery that went through, to some of its users at least."""

    save_result(delivery, result)
    delivery.drop_credential()
    if result.failures:
        delivery.status = Status.PARTIALLY_DELIVERED
        delivery.error = f"Could not deliver to: {', '.join(result.failures)}"
    else:
        delivery.status = Status.DELIVERED
        delivery.error = ""
    delivery.save()

    logger.info(
        "Recording %s delivered with %s%s",
        delivery.recording_id,
        delivery.backend,
        f" ({delivery.destination_id})" if delivery.destination_id else "",
    )
    audit_delivery(
        delivery,
        destination_id=delivery.destination_id or None,
        failures=len(result.failures) or None,
    )


def fail(delivery: models.RecordingDelivery, error: Exception) -> None:
    """Save a delivery that failed, and drop its credential.

    When the error carries a result, something exists at the destination: the
    delivery is partially delivered.
    """

    logger.error(
        "Failed to deliver recording %s with %s: %s",
        delivery.recording_id,
        delivery.backend,
        error,
    )

    result = getattr(error, "result", None)
    if result is not None:
        save_result(delivery, result)
        delivery.status = Status.PARTIALLY_DELIVERED
    else:
        delivery.status = Status.FAILED
    delivery.drop_credential()
    delivery.error = str(error)
    delivery.save()

    audit_delivery(
        delivery, error=error, destination_id=delivery.destination_id or None
    )
