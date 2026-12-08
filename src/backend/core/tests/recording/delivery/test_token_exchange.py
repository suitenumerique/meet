"""Tests for the tokens exchanged with Menshen, to deliver on behalf of a user."""

# pylint: disable=redefined-outer-name,unused-argument

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs

from django.utils import timezone as django_timezone

import httpx2
import pytest
from freezegun import freeze_time

from core import factories
from core.recording.delivery.authentication.base import Credential
from core.recording.delivery.authentication.token_exchange import (
    MENSHEN_TIMEOUT,
    TokenExchangeAuthentication,
    get_menshen_client,
)
from core.recording.delivery.exceptions import (
    DeliveryAuthenticationError,
    DeliveryInvalidBackendError,
)
from core.tests.conftest import DRIVE_SCOPE, MENSHEN_SERVER_URL

EXCHANGE_ENDPOINT = f"{MENSHEN_SERVER_URL}/auth/token/exchange/"
SESSION_KEY = "recording_delivery:drive"
# Opaque tokens shorter than 43 characters are refused by the client
EXCHANGED_TOKEN = "exchanged-token".ljust(43, "x")


@pytest.fixture(autouse=True)
def configured(menshen_settings, encryption_key):
    """Configure Menshen, and the key encrypting tokens."""


@pytest.fixture
def authentication():
    """Exchange tokens for Drive."""
    return TokenExchangeAuthentication(audience="drive", scope=DRIVE_SCOPE)


def make_request(user=None):
    """Return a request of the user, whose session is empty."""
    return SimpleNamespace(user=user, session={})


def log_in(authentication, request, user, *, expires_in=timedelta(days=8)):
    """Keep an exchanged token in the session of the user, as a login does."""
    with mock.patch.object(
        TokenExchangeAuthentication,
        "exchange",
        return_value=Credential(
            {"token": EXCHANGED_TOKEN}, django_timezone.now() + expires_in
        ),
    ):
        authentication.on_login(
            request, user, "user-access-token", session_key=SESSION_KEY
        )


def exchange_response(**overrides):
    """Return a successful token exchange response body."""
    return {
        "access_token": EXCHANGED_TOKEN,
        "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "token_type": "bearer",
        "expires_in": 7200,
        "grants": [],
        **overrides,
    }


@pytest.mark.parametrize(
    "parameters", [{}, {"audience": "drive"}, {"scope": DRIVE_SCOPE}]
)
def test_parameters_required(parameters):
    """An audience and a scope are required: Menshen refuses an empty scope."""
    with pytest.raises(DeliveryInvalidBackendError, match="audience and a scope"):
        TokenExchangeAuthentication(**parameters)


@pytest.mark.parametrize(
    "setting",
    [
        "MENSHEN_SERVER_URL",
        "MENSHEN_CLIENT_ID",
        "MENSHEN_CLIENT_SECRET",
        "OIDC_STORE_REFRESH_TOKEN_KEY",
    ],
)
def test_settings_required(settings, setting):
    """Menshen, and the key encrypting tokens, are required."""
    setattr(settings, setting, None)

    with pytest.raises(DeliveryInvalidBackendError, match=setting):
        TokenExchangeAuthentication(audience="drive", scope=DRIVE_SCOPE)


def test_menshen_client_has_a_timeout():
    """The user waits for Menshen to log in: its calls are bounded."""
    with get_menshen_client() as client:
        assert client.config.requests_timeout == MENSHEN_TIMEOUT


@freeze_time("2026-11-19 10:00:00")
def test_exchange(httpx2_mock, authentication):
    """The access token of the user is exchanged for a token targeting the
    audience, with the configured scopes."""
    httpx2_mock.add_response(
        method="POST", url=EXCHANGE_ENDPOINT, json=exchange_response()
    )

    credential = authentication.exchange("user-access-token")

    assert credential.data == {"token": EXCHANGED_TOKEN}
    assert credential.expires_at == datetime(
        2026, 11, 19, 10, 0, tzinfo=timezone.utc
    ) + timedelta(seconds=7200)

    request = httpx2_mock.get_request()
    assert request.headers["Authorization"].startswith("Basic ")
    assert parse_qs(request.content.decode()) == {
        "subject_token": ["user-access-token"],
        "subject_token_type": ["urn:ietf:params:oauth:token-type:access_token"],
        "grant_type": ["urn:ietf:params:oauth:grant-type:token-exchange"],
        "audience": ["drive"],
        "scope": [DRIVE_SCOPE],
    }


@pytest.mark.parametrize(
    "response",
    [
        {"status_code": 400, "json": {"error": "invalid_target"}},
        {"status_code": 500},
        {"json": {"unexpected": "field"}},
    ],
)
def test_exchange_refused(httpx2_mock, authentication, response):
    """A refused, failed or unparsable exchange gives no credential."""
    httpx2_mock.add_response(method="POST", url=EXCHANGE_ENDPOINT, **response)

    with pytest.raises(DeliveryAuthenticationError, match="Menshen token exchange"):
        authentication.exchange("user-access-token")


def test_exchange_unreachable(httpx2_mock, authentication):
    """An unreachable Menshen gives no credential."""
    httpx2_mock.add_exception(httpx2.ConnectError("Connection refused"))

    with pytest.raises(DeliveryAuthenticationError, match="Menshen token exchange"):
        authentication.exchange("user-access-token")


@pytest.mark.parametrize(("expires_in", "warned"), [(3599, True), (3600, False)])
def test_exchange_short_lived(  # noqa: PLR0913, PLR0917  # pylint: disable=too-many-arguments,too-many-positional-arguments
    httpx2_mock, authentication, caplog, settings, expires_in, warned
):
    """A token expiring before the session is a configuration mistake."""
    settings.SESSION_COOKIE_AGE = 3600
    httpx2_mock.add_response(
        method="POST",
        url=EXCHANGE_ENDPOINT,
        json=exchange_response(expires_in=expires_in),
    )

    authentication.exchange("user-access-token")

    assert ("less than sessions" in caplog.text) is warned


@pytest.mark.django_db
def test_on_login_keeps_the_token(authentication):
    """The token is kept, encrypted, and can be captured back by its user."""
    user = factories.UserFactory()
    request = make_request(user)

    log_in(authentication, request, user)

    assert EXCHANGED_TOKEN not in str(request.session)
    credential = authentication.capture(request, session_key=SESSION_KEY)
    assert credential.data == {"token": EXCHANGED_TOKEN}
    assert credential.expires_at > django_timezone.now() + timedelta(days=7)


@pytest.mark.django_db
def test_on_login_without_access_token(authentication, httpx2_mock):
    """Without an access token, there is nothing to exchange."""
    user = factories.UserFactory()
    request = make_request(user)

    with pytest.raises(DeliveryAuthenticationError, match="No access token"):
        authentication.on_login(request, user, None, session_key=SESSION_KEY)

    assert not httpx2_mock.get_requests()
    assert request.session == {}


@pytest.mark.django_db
def test_capture_empty_session(authentication):
    """A session opened before recordings were delivered to Drive has no token."""
    with pytest.raises(DeliveryAuthenticationError, match="No token"):
        authentication.capture(
            make_request(factories.UserFactory()), session_key=SESSION_KEY
        )


@pytest.mark.django_db
def test_capture_session_of_someone_else(authentication):
    """A recording is never delivered to the Drive of someone else."""
    user = factories.UserFactory()
    request = make_request(user)
    log_in(authentication, request, user)
    request.user = factories.UserFactory()

    with pytest.raises(DeliveryAuthenticationError, match="No token"):
        authentication.capture(request, session_key=SESSION_KEY)


@pytest.mark.django_db
def test_capture_expired(authentication):
    """An expired token cannot be used."""
    user = factories.UserFactory()
    request = make_request(user)
    log_in(authentication, request, user, expires_in=timedelta(seconds=-1))

    with pytest.raises(DeliveryAuthenticationError, match="expired"):
        authentication.capture(request, session_key=SESSION_KEY)


@pytest.mark.django_db
def test_capture_other_audience(authentication):
    """A token targeting another audience cannot be used."""
    user = factories.UserFactory()
    request = make_request(user)
    log_in(authentication, request, user)

    other = TokenExchangeAuthentication(audience="other", scope=DRIVE_SCOPE)
    with pytest.raises(DeliveryAuthenticationError, match="another audience"):
        other.capture(request, session_key=SESSION_KEY)


@pytest.mark.django_db
def test_capture_key_rotated(authentication):
    """A token encrypted with another key cannot be used."""
    user = factories.UserFactory()
    request = make_request(user)
    log_in(authentication, request, user)
    request.session[SESSION_KEY]["token"] = "encrypted-with-another-key"

    with pytest.raises(DeliveryAuthenticationError, match="decrypted"):
        authentication.capture(request, session_key=SESSION_KEY)


def test_resolve_as_is(authentication):
    """The exchanged token is used as captured."""
    credential = Credential({"token": EXCHANGED_TOKEN})
    assert authentication.resolve(credential) is credential
