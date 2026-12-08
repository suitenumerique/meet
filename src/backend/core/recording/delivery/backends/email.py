"""Leave the recording in the object storage, and email a download link."""

import logging
import smtplib

from django.conf import settings
from django.utils.translation import get_language, gettext_noop

from celery.exceptions import OperationalError as CeleryOperationalError

from core import models
from core.recording.delivery.backends.base import BaseBackend, DeliveryResult
from core.recording.delivery.exceptions import DeliveryError
from core.recording.event.notification import get_recording_download_base_url
from core.tasks.mail import send_email

logger = logging.getLogger(__name__)


class EmailBackend(BaseBackend):
    """Leave the recording in the object storage, and email a download link to
    everyone with access to it: its starter, and the room's owners and
    administrators when it started.

    The default. No authentication, no transfer: the smallest backend there is.
    """

    # It only queues one email per user, rendered and sent by a worker.
    inline = True

    def deliver(self, delivery, file, credential=None) -> DeliveryResult:
        """Queue an email to every user with access to the recording.

        The email links to a page of the frontend where they can download it.
        """

        recording = delivery.recording
        accesses = (
            models.RecordingAccess.objects.select_related("user")
            .filter(recording_id=recording.id)
            .order_by("created_at")
        )

        if not accesses:
            raise DeliveryError(f"No owner found for recording {recording.id}")

        link = f"{get_recording_download_base_url()}/{recording.id}"
        context = {
            "room_name": recording.room.name,
            "recording_expiration_days": settings.RECORDING_EXPIRATION_DAYS,
            "link": link,
        }

        failures = []

        # One email per user rather than a batch: each is personalized (timezone,
        # language), and a recording has a few users, not thousands.
        for access in accesses:
            user = access.user
            local_created_at = recording.created_at.astimezone(user.timezone)
            try:
                send_email.delay(
                    template="screen_recording",
                    subject=gettext_noop("Your recording is ready"),
                    recipients=[user.email],
                    language=user.language or get_language(),
                    context={
                        **context,
                        "recording_date": local_created_at.strftime("%Y-%m-%d"),
                        "recording_time": local_created_at.strftime("%H:%M"),
                    },
                )
            except (smtplib.SMTPException, CeleryOperationalError) as exception:
                logger.error("notification could not be sent: %s", exception)
                failures.append(user.email)

        if len(failures) == len(accesses):
            raise DeliveryError("No email could be sent.")

        return DeliveryResult(destination_url=link, failures=failures)
