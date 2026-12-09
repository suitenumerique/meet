"""Fixtures for tests in the Meet core application"""

from unittest import mock

import pytest
from cryptography.fernet import Fernet
from dockerflow.logging import request_id_context

from core.audit.testing import capture_audit
from core.recording.delivery.handler import delivery_backends
from core.utils import get_cipher_suite, get_menshen_client

USER = "user"
TEAM = "team"
VIA = [USER, TEAM]

DRIVE_API = "https://drive.example.com/external_api/v1.0"
DRIVE_FRONTEND = "https://drive.example.com"
DRIVE_SCOPE = "drive:item:create drive:item:upload-ended"
MENSHEN_SERVER_URL = "https://menshen.example.com"


def drive_definition(**parameters):
    """Return the declaration of the "drive" alias, as the settings build it."""
    return {
        "BACKEND": "core.recording.delivery.backends.drive.DriveBackend",
        "PARAMETERS": {
            "api_base_url": DRIVE_API,
            "frontend_base_url": DRIVE_FRONTEND,
            "folder_name": "Recordings",
            "share_batch_size": 100,
            "upload_acl": "private",
            "api_timeout": 30,
            "upload_timeout": 300,
            **parameters,
        },
        "AUTHENTICATION": {
            "BACKEND": (
                "core.recording.delivery.authentication.token_exchange."
                "TokenExchangeAuthentication"
            ),
            "PARAMETERS": {"audience": "drive", "scope": DRIVE_SCOPE},
        },
        "FALLBACK": "email",
    }


@pytest.fixture
def mock_user_get_teams():
    """Mock for the "get_teams" method on the User model."""
    with mock.patch("core.models.User.get_teams") as mock_get_teams:
        yield mock_get_teams


@pytest.fixture(autouse=True)
def reset_delivery_backends():
    """Forget the delivery backends built, at startup or by another test: each
    test builds them from its own settings."""
    delivery_backends.reset()
    yield
    delivery_backends.reset()


@pytest.fixture
def encryption_key(settings):
    """Configure the key encrypting tokens at rest, e.g. on recording deliveries."""
    settings.OIDC_STORE_REFRESH_TOKEN_KEY = Fernet.generate_key().decode()
    get_cipher_suite.cache_clear()
    yield settings.OIDC_STORE_REFRESH_TOKEN_KEY
    get_cipher_suite.cache_clear()


@pytest.fixture
def menshen_settings(settings):
    """Configure Meet as a client of Menshen."""
    settings.MENSHEN_SERVER_URL = MENSHEN_SERVER_URL
    settings.MENSHEN_CLIENT_ID = "meet"
    settings.MENSHEN_CLIENT_SECRET = "meet-secret"
    get_menshen_client.cache_clear()
    yield
    get_menshen_client.cache_clear()


@pytest.fixture
def drive_delivery(settings, encryption_key, menshen_settings):  # pylint: disable=redefined-outer-name,unused-argument
    """Deliver recordings to Drive, with a token exchanged with Menshen."""
    settings.RECORDING_DELIVERY_BACKENDS = {"drive": drive_definition()}
    settings.RECORDING_DELIVERY_DEFAULT_BACKEND = "drive"
    return settings.RECORDING_DELIVERY_BACKENDS["drive"]


@pytest.fixture
def audit_events():
    """Collect the audit events emitted during the test, as dicts."""
    with capture_audit() as events:
        yield events


@pytest.fixture(autouse=True)
def isolated_request_id():
    """Keep dockerflow's request id from leaking from one test to the next.

    Its middleware sets the context variable on every request the test client
    makes and never clears it, which would make the trace id of a later test
    depend on the order tests ran in.
    """
    token = request_id_context.set(None)
    yield
    request_id_context.reset(token)
