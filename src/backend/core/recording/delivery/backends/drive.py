"""Copy a finished recording to La Suite Drive, then share it.

The recording is streamed from the object storage to the Drive of the user who
started it, into a dedicated folder, then shared with the room's owners and
administrators, as copied when the recording started. Drive emails the people it
is shared with. The object storage copy stays until it expires.
"""

import logging
from dataclasses import replace

from core import models
from core.recording.delivery.backends.base import (
    BaseBackend,
    DeliveryResult,
    is_temporary,
)
from core.recording.delivery.exceptions import (
    DeliveryAuthenticationError,
    DeliveryError,
    DeliveryInvalidBackendError,
    DeliveryTemporaryError,
)
from core.services.drive import (
    DEFAULT_API_TIMEOUT,
    DEFAULT_UPLOAD_TIMEOUT,
    DriveError,
    DriveResponseError,
    LasuiteDriveClient,
)

logger = logging.getLogger(__name__)

# Role the room's owners and administrators get on the file.
SHARE_ROLE = "owner"


def translate(error: DriveError) -> DeliveryError:
    """Turn an error of Drive's client into one of the delivery family."""

    if isinstance(error, DriveResponseError):
        return DeliveryError(str(error))
    if error.status_code in (401, 403):
        return DeliveryAuthenticationError(str(error))
    if is_temporary(error.status_code):
        return DeliveryTemporaryError(str(error))
    return DeliveryError(str(error))


class DriveBackend(BaseBackend):
    """Copy the recording to the Drive of its starter, and share it.

    Parameters:
        api_base_url: Drive's external API, e.g.
            https://drive.example.com/external_api/v1.0
        frontend_base_url: Drive's interface, to link to the file.
        folder_name: folder at the root of the user's Drive, created when missing.
        share_batch_size: most emails shared with in one call. Drive refuses
            larger batches: keep it within Drive's BATCH_SHARE_MAX_ROWS.
        upload_acl: Drive's AWS_S3_UPLOAD_ACL, signed into its upload URLs, so
            sent along with the file. "default" or empty: none.
        api_timeout: seconds Drive's API may stay silent before a call fails.
        upload_timeout: seconds the upload of the file may make no progress, its
            final answer included, before it fails.
    """

    def __init__(  # noqa: PLR0913
        self,
        *,
        api_base_url: str | None = None,
        frontend_base_url: str | None = None,
        folder_name: str = "Recordings",
        share_batch_size: int = 100,
        upload_acl: str | None = "private",
        api_timeout: float = DEFAULT_API_TIMEOUT,
        upload_timeout: float = DEFAULT_UPLOAD_TIMEOUT,
    ):  # pylint: disable=too-many-arguments
        missing = [
            name
            for name, value in (
                ("api_base_url", api_base_url),
                ("frontend_base_url", frontend_base_url),
                ("folder_name", folder_name),
            )
            if not value
        ]
        if missing:
            raise DeliveryInvalidBackendError(f"Drive requires {', '.join(missing)}.")

        for name, value in (
            ("share_batch_size", share_batch_size),
            ("api_timeout", api_timeout),
            ("upload_timeout", upload_timeout),
        ):
            if value <= 0:
                raise DeliveryInvalidBackendError(f"{name} must be positive.")

        self.api_base_url = api_base_url
        self.frontend_base_url = frontend_base_url.rstrip("/")
        self.folder_name = folder_name
        self.share_batch_size = share_batch_size
        # Drive's own sentinel for "let the bucket's default ACL apply"
        self.upload_acl = None if upload_acl in (None, "", "default") else upload_acl
        self.api_timeout = api_timeout
        self.upload_timeout = upload_timeout

    def deliver(self, delivery, file, credential) -> DeliveryResult:
        """Upload the recording, then share it.

        The upload may be tried again, while no complete file can be in Drive.
        The sharing is not: once the file is in Drive, an error carries it.
        """

        token = credential.data.get("token") if credential else None
        if not token:
            raise DeliveryAuthenticationError("No token to call Drive with.")

        with LasuiteDriveClient(
            token,
            base_url=self.api_base_url,
            api_timeout=self.api_timeout,
            upload_timeout=self.upload_timeout,
        ) as drive:
            try:
                folder = self._get_or_create_folder(drive)
                item_id = self._upload(drive, file, folder["id"])
            except DriveError as exc:
                raise translate(exc) from exc

            result = self._get_result(item_id)

            try:
                failures = self._share(drive, delivery, item_id)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                raise DeliveryError(
                    f"Could not share the recording: {exc}", result=result
                ) from exc

        return replace(result, failures=failures)

    def get_url(self, item_id: str) -> str:
        """Return the link to a file in Drive's interface."""
        return f"{self.frontend_base_url}/explorer/items/files/{item_id}"

    def _get_result(self, item_id: str) -> DeliveryResult:
        """Return what the service saves about a file in Drive."""
        return DeliveryResult(
            destination_id=item_id, destination_url=self.get_url(item_id)
        )

    def _get_or_create_folder(self, drive: LasuiteDriveClient) -> dict:
        """Return the user's recordings folder, at the root of their Drive."""
        return drive.find_root_folder(self.folder_name) or drive.create_folder(
            self.folder_name
        )

    def _upload(self, drive: LasuiteDriveClient, file, parent_id: str) -> str:
        """Stream the recording to a new file, return its ID.

        A file left incomplete by a failure is deleted, if Drive allows it: until
        its upload is declared over, Drive does not make it available anyway.

        Raises:
            DriveError: nothing is available in Drive, trying again is safe.
            DeliveryError: the file may be available in Drive, trying again could
                duplicate it.
        """

        with file.open() as stream:
            item = drive.create_file(
                filename=file.name, size=stream.size, parent_id=parent_id
            )

            item_id = item["id"]

            try:
                drive.upload_content(
                    policy_url=item["policy"],
                    stream=stream.chunks,
                    content_length=stream.size,
                    content_type=stream.content_type,
                    acl=self.upload_acl,
                )
            except DriveError:
                self._delete_incomplete(drive, item_id)
                raise

        try:
            drive.complete_upload(item_id)
        except DriveError as exc:
            deleted = self._delete_incomplete(drive, item_id)
            # Without a clear answer, Drive may have made the file available
            if not deleted and is_temporary(exc.status_code):
                raise DeliveryError(
                    f"Drive may not have completed the upload: {exc}",
                    result=self._get_result(item_id),
                ) from exc
            raise

        return item_id

    @staticmethod
    def _delete_incomplete(drive: LasuiteDriveClient, item_id: str) -> bool:
        """Delete a file whose upload failed, return whether it is gone."""

        try:
            drive.delete_item(item_id)
        except DriveError as exc:
            if exc.status_code == 404:
                return True
            logger.warning(
                "Could not delete the incomplete Drive item %s: %s", item_id, exc
            )
            return False
        return True

    @staticmethod
    def get_share_recipients(delivery: models.RecordingDelivery) -> list[str]:
        """Return the emails to share the file with: the recording owners but
        the starter.

        Recording owners are the room's owners and administrators when the
        recording started, see `Recording.grant_initial_accesses`.
        """

        accesses = (
            models.RecordingAccess.objects.filter(
                recording_id=delivery.recording_id,
                role=models.RoleChoices.OWNER,
                user__isnull=False,
            )
            .exclude(user_id=delivery.user_id)
            .select_related("user")
            .order_by("created_at")
        )
        return [access.user.email for access in accesses if access.user.email]

    def _share(
        self, drive: LasuiteDriveClient, delivery: models.RecordingDelivery, item_id
    ) -> list[str]:
        """Share the file with the recording owners, return the emails it failed for."""

        failures = []
        recipients = self.get_share_recipients(delivery)
        size = self.share_batch_size

        for start in range(0, len(recipients), size):
            batch = recipients[start : start + size]
            try:
                drive.share_with_emails(item_id, batch, SHARE_ROLE)
            except DriveError as exc:
                logger.warning(
                    "Could not share recording %s with %s in Drive: %s",
                    delivery.recording_id,
                    ", ".join(batch),
                    exc,
                )
                failures.extend(batch)

        return failures
