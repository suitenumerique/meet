"""Fixtures for tests in the Meet core application"""

import json
from unittest import mock

import pytest
from dockerflow.logging import request_id_context

from core.audit.testing import capture_audit
from core.livekit.clusters import get_livekit_clusters
from core.services.lobby import LobbyService
from core.services.presence import PresenceCache
from core.tests.utils import livekit_cluster_entry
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


@pytest.fixture
def two_livekit_clusters(settings):
    """Register the Paris and Lyon LiveKit clusters, Paris being the default.

    Each has its own API key and secret. Return both clusters, Paris first.
    """
    settings.LIVEKIT_CLUSTERS = json.dumps(
        [livekit_cluster_entry("paris"), livekit_cluster_entry("lyon")]
    )
    return get_livekit_clusters()


@pytest.fixture
def room_cleanup(settings):
    """
    Mock clearing the presence and lobby caches of rooms and return both mocks.
    Telephony and roomkit are off, as several clusters need: rooms have no SIP
    dispatch rule to delete.
    """
    settings.ROOM_TELEPHONY_ENABLED = False
    settings.ROOMKIT_ENABLED = False
    with (
        mock.patch.object(PresenceCache, "clear_room") as clear_presence,
        mock.patch.object(LobbyService, "clear_room_cache") as clear_lobby,
    ):
        yield clear_presence, clear_lobby
