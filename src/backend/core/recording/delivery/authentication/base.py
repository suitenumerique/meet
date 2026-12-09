"""Interface every delivery authentication implements."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone


@dataclass(frozen=True)
class Credential:
    """What a backend calls its destination with.

    Its data is shaped by the authentication class that captured it. The
    service keeps it on the delivery as JSON, encrypted.
    """

    data: dict
    expires_at: datetime | None = None

    @property
    def is_expired(self) -> bool:
        """Tell whether the credential is known to be expired."""
        return self.expires_at is not None and self.expires_at <= timezone.now()


class BaseAuthentication(ABC):
    """How a backend gets a credential to act on behalf of a user.

    One instance per alias of RECORDING_DELIVERY_BACKENDS, built with the
    PARAMETERS of its AUTHENTICATION, which it validates.

    The user is there when the recording starts, the delivery runs later,
    often in a worker: hence capture(), then resolve().
    """

    # False when the backend works without a credential: such a delivery can
    # always be sent again.
    requires_credential: bool = True

    def on_login(  # noqa: B027
        self, request, user, access_token, *, session_key: str
    ) -> None:
        """Optional. The user logged in, their access token is fresh.

        Keep what capture() will need under `session_key`. May raise: the
        service logs it, and the user logs in anyway.
        """

    @abstractmethod
    def capture(self, request, *, session_key: str) -> Credential | None:
        """The recording starts: return what the delivery will need.

        e.g. an exchanged token. Give it an expiration whenever possible: nothing
        drops the credential of a recording that fails before being delivered.

        Raises:
            DeliveryAuthenticationError
        """

    def resolve(self, credential: Credential | None) -> Credential | None:
        """Turn what was captured into a usable credential, right before the delivery.

        By default, return it unchanged. Override it when a credential can go stale,
        e.g. to refresh a token: when the credential returned differs, the service
        saves it on the delivery before calling the backend.
        """
        return credential


class NoAuthentication(BaseAuthentication):
    """For backends that act on their own, e.g. sending emails."""

    requires_credential = False

    def capture(self, request, *, session_key: str) -> None:
        """Nothing to capture."""
        return None
