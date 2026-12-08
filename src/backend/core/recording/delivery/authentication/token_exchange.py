"""Exchange the user's access token with Menshen for a token targeting a service.

The exchange happens when the user logs in, the only time their access token is
sure to be fresh. The exchanged token is kept encrypted in their session, and a
recording that starts gets a copy of it, used once the recording is over.

A token is never revoked, but left to expire: the recordings of a session share
it, and may be delivered after the user logged out.
"""

import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from menshen_client import (
    Configuration,
    MenshenClientError,
    TokenExchangeClient,
    TokenExchangeRequest,
    TokenType,
)

from core import utils
from core.recording.delivery.authentication.base import (
    BaseAuthentication,
    Credential,
)
from core.recording.delivery.exceptions import (
    DeliveryAuthenticationError,
    DeliveryInvalidBackendError,
)

logger = logging.getLogger(__name__)

# Timeout of Menshen calls, in seconds: the user waits for them to log in.
MENSHEN_TIMEOUT = 3.0

# Meet's own settings the exchange needs.
REQUIRED_SETTINGS = (
    "MENSHEN_SERVER_URL",
    "MENSHEN_CLIENT_ID",
    "MENSHEN_CLIENT_SECRET",
    "OIDC_STORE_REFRESH_TOKEN_KEY",
)


def get_menshen_client() -> TokenExchangeClient:
    """Return a client for Menshen, authenticated as Meet. Close it after use."""

    return TokenExchangeClient(
        config=Configuration(
            settings.MENSHEN_CLIENT_ID,
            settings.MENSHEN_CLIENT_SECRET,
            settings.MENSHEN_SERVER_URL,
            requests_timeout=MENSHEN_TIMEOUT,
        )
    )


class TokenExchangeAuthentication(BaseAuthentication):
    """Exchange the user's access token with Menshen, when they log in.

    The exchanged token lasts as long as Menshen's exchange rule says, which is
    meant to outlast the session, and the recordings started in it.

    Parameters:
        audience: the audience the target service is registered under in Menshen.
        scope: space-separated scopes asked for. Menshen refuses the whole
            exchange if its rule does not grant them all, and an empty scope.
    """

    def __init__(self, *, audience: str | None = None, scope: str | None = None):
        if not audience or not scope:
            raise DeliveryInvalidBackendError(
                "Token exchange requires an audience and a scope."
            )

        missing = [name for name in REQUIRED_SETTINGS if not getattr(settings, name)]
        if missing:
            raise DeliveryInvalidBackendError(
                f"Token exchange requires {', '.join(missing)}."
            )

        self.audience = audience
        self.scope = scope

    def exchange(self, access_token: str) -> Credential:
        """Exchange an access token for a token targeting the audience."""

        exchange_request = TokenExchangeRequest(
            subject_token=access_token,
            subject_token_type=TokenType.ACCESS_TOKEN,
            audience=self.audience,
            scope=self.scope,
        )

        try:
            with get_menshen_client() as client:
                response = client.exchange(exchange_request)
        except MenshenClientError as exc:
            raise DeliveryAuthenticationError(
                f"Menshen token exchange failed: {exc}"
            ) from exc

        if response.expires_in < settings.SESSION_COOKIE_AGE:
            logger.warning(
                "Menshen tokens for %s last %ds, less than sessions (%ds): "
                "recordings started late in a session cannot be delivered",
                self.audience,
                response.expires_in,
                settings.SESSION_COOKIE_AGE,
            )

        return Credential(
            {"token": response.access_token},
            timezone.now() + timedelta(seconds=response.expires_in),
        )

    def on_login(self, request, user, access_token, *, session_key: str) -> None:
        """Exchange the user's access token, and keep the result in their session."""

        if not access_token:
            raise DeliveryAuthenticationError("No access token to exchange.")

        credential = self.exchange(access_token)

        request.session[session_key] = {
            "user_id": str(user.pk),
            "audience": self.audience,
            "token": utils.encrypt_secret(credential.data["token"]),
            "expires_at": (
                credential.expires_at.isoformat() if credential.expires_at else None
            ),
        }

    def capture(self, request, *, session_key: str) -> Credential:
        """Return the token kept in the session of the user.

        Raises:
            DeliveryAuthenticationError: there is none, or it cannot be used (anymore).
        """

        stored = request.session.get(session_key)

        if not stored or stored.get("user_id") != str(request.user.pk):
            raise DeliveryAuthenticationError("No token in the session.")

        if stored.get("audience") != self.audience:
            raise DeliveryAuthenticationError(
                "The token of the session targets another audience."
            )

        expires_at = stored["expires_at"] and datetime.fromisoformat(
            stored["expires_at"]
        )
        if expires_at and expires_at <= timezone.now():
            raise DeliveryAuthenticationError("The token of the session has expired.")

        try:
            value = utils.decrypt_secret(stored["token"])
        except utils.SecretDecryptionError as exc:
            raise DeliveryAuthenticationError(
                "The token of the session cannot be decrypted."
            ) from exc

        return Credential({"token": value}, expires_at)
