"""Fixtures for tests in the Meet core application"""

from unittest import mock

from django.core.cache import cache

import pytest
from dockerflow.logging import request_id_context

from core.audit.testing import capture_audit
from core.utils import get_menshen_client

USER = "user"
TEAM = "team"
VIA = [USER, TEAM]

MENSHEN_SERVER_URL = "https://menshen.example.com"


@pytest.fixture
def mock_user_get_teams():
    """Mock for the "get_teams" method on the User model."""
    with mock.patch("core.models.User.get_teams") as mock_get_teams:
        yield mock_get_teams


@pytest.fixture
def local_cache(settings):
    """A cache in this process alone, for tests that clear it or read it back.

    The suite runs under xdist and the session backend lives in the shared
    cache, so clearing that one logs out whatever runs in the other worker.
    """
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "local_cache",
        }
    }
    cache.clear()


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
