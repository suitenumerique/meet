"""Interface every recording delivery backend implements, and what it is handed."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.conf import settings

import httpx2
from lasuite.configuration.values import SecretFileValue

from core import utils
from core.recording.delivery.exceptions import DeliveryError, DeliveryTemporaryError

if TYPE_CHECKING:
    from core.models import RecordingDelivery
    from core.recording.delivery.authentication.base import Credential

# Timeouts of the object storage download, in seconds: 10 to connect, then one
# accommodating a whole recording being relayed.
DOWNLOAD_TIMEOUT = httpx2.Timeout(1800, connect=10)

# Size of the chunks the recording is relayed in, in bytes.
DOWNLOAD_CHUNK_SIZE = 1024 * 1024


def is_temporary(status_code: int | None) -> bool:
    """Tell whether a failed HTTP call is worth another attempt.

    No status code means no answer at all: a connection error, a timeout.
    """
    return status_code is None or status_code == 429 or status_code >= 500


def read_secret(variable: str) -> str | None:
    """Return a secret, from the file `{variable}_FILE` names, else `{variable}`.

    For backends declared in RECORDING_DELIVERY_EXTRA_BACKENDS: their PARAMETERS
    are plain JSON, so they name the variable holding a secret rather than hold it.
    """
    return SecretFileValue(None, environ_name=variable, environ_prefix=None)


@dataclass(frozen=True)
class RecordingStream:
    """An open download of the recording from the object storage.

    `chunks` yields the bytes as stored, `size` of them in all.
    """

    chunks: Iterator[bytes]
    size: int
    content_type: str


@dataclass(frozen=True)
class RecordingFile:
    """The recording in the object storage.

    This class should always be used to reach the file. No backend deals with
    signed URLs.
    """

    name: str
    key: str

    @contextmanager
    def open(self) -> Generator[RecordingStream]:
        """Stream the recording, never holding it as a whole in memory or on disk.

        Raises:
            DeliveryTemporaryError: the object storage is unreachable, or failing.
            DeliveryError: the recording cannot be downloaded.
        """

        url = utils.generate_download_s3_url(
            self.key,
            expires_in=settings.RECORDING_DELIVERY_SIGNED_URL_EXPIRY_SECONDS,
            override_domain=False,
        )

        message = "Could not download the recording from the object storage"
        with httpx2.Client(timeout=DOWNLOAD_TIMEOUT, follow_redirects=True) as client:
            try:
                response = client.send(client.build_request("GET", url), stream=True)
                response.raise_for_status()
            except httpx2.HTTPError as exc:
                status_code = (
                    exc.response.status_code
                    if isinstance(exc, httpx2.HTTPStatusError)
                    else None
                )
                error_class = (
                    DeliveryTemporaryError
                    if is_temporary(status_code)
                    else DeliveryError
                )
                suffix = f" ({status_code})" if status_code else ""
                raise error_class(f"{message}{suffix}") from exc

            try:
                content_length = response.headers.get("Content-Length")
                if content_length is None:
                    raise DeliveryError(
                        "The object storage did not return the recording size."
                    )

                size = int(content_length)
                if size == 0:
                    raise DeliveryError("The recording is empty.")

                # Raw bytes, as the size counts them: not decoded from any
                # Content-Encoding
                yield RecordingStream(
                    chunks=response.iter_raw(DOWNLOAD_CHUNK_SIZE),
                    size=size,
                    content_type=response.headers.get(
                        "Content-Type", "application/octet-stream"
                    ),
                )
            finally:
                response.close()


@dataclass(frozen=True)
class DeliveryResult:
    """What the service saves on the delivery.

    With `failures`, the recording reached some of its users only: the delivery
    is saved as partially delivered.
    """

    destination_id: str = ""
    destination_url: str = ""
    failures: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)


class BaseBackend(ABC):
    """Interface every recording delivery backend implements.

    One instance per alias of RECORDING_DELIVERY_BACKENDS, built with its
    PARAMETERS as keyword arguments, which it validates, raising
    DeliveryInvalidBackendError. It holds nothing about a user: the delivery and
    the credential come as arguments.
    """

    # How the service runs deliver():
    # - False: in a `deliver_recording` task, tried again on DeliveryTemporaryError.
    # - True: directly, in the request ending the recording, once. May be used for
    # tasks handling their own queues.
    inline: bool = False

    @abstractmethod
    def deliver(
        self,
        delivery: RecordingDelivery,
        file: RecordingFile,
        credential: Credential | None,
    ) -> DeliveryResult:
        """Make the recording available to its users.

        Statuses are the service's: a backend returns a result, or raises.

        Raises:
            DeliveryTemporaryError: worth another attempt (timeout, 429, 5xx).
                Only while nothing exists at the destination: clean up first.
            DeliveryError: the delivery fails for good. Once something exists
                at the destination, it carries it in its result.
        """
