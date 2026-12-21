"""Fixtures for tests in the Meet core application"""

import json
from unittest import mock
from uuid import uuid4

from django.core.cache import cache

import pytest
from dockerflow.logging import request_id_context

from core import utils
from core.audit.testing import capture_audit
from core.livekit.clusters import get_livekit_clusters
from core.services.lobby import LobbyService
from core.services.presence import PresenceCache
from core.services.room_management import RoomManagement
from core.tests.utils import (
    FakeLiveKitClusters,
    FakeLiveKitServer,
    livekit_cluster_entry,
    livekit_room,
    open_livekit_breaker,
)
from core.utils import get_menshen_client

USER = "user"
TEAM = "team"
VIA = [USER, TEAM]

MENSHEN_SERVER_URL = "https://menshen.example.com"


def pytest_configure(config):
    """Register the markers of the tests in the Meet core application."""
    config.addinivalue_line(
        "markers",
        "real_livekit_room_creation: create LiveKit rooms through the LiveKit "
        "API rather than the fake_livekit_room_creation fixture",
    )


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
def fake_livekit_room_creation(request):
    """Create LiveKit rooms without calling LiveKit.

    Credentials are handed out only once the LiveKit room is created on its
    cluster, so every join would otherwise call LiveKit. Each LiveKit room
    created is described by livekit_room(), with CREATED_LIVEKIT_ROOM_SID as
    SID and CREATED_LIVEKIT_ROOM_TIME_MS as creation time. Return the mock
    standing for RoomManagement.create_room, or None in tests marked
    real_livekit_room_creation, which go through the real one.
    """
    if request.node.get_closest_marker("real_livekit_room_creation"):
        yield None
        return
    with mock.patch.object(
        RoomManagement,
        "create_room",
        return_value=livekit_room(),
    ) as create_room:
        yield create_room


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
def fake_livekit_clusters():
    """Stand for the room services of the LiveKit clusters with a
    FakeLiveKitClusters, which every LiveKit API client calls, and return it.

    LiveKit rooms are created through it only in tests marked
    real_livekit_room_creation.
    """
    fake = FakeLiveKitClusters()
    with mock.patch.object(utils, "create_livekit_client", side_effect=fake.client):
        yield fake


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
def three_livekit_clusters(settings):
    """
    Register the Paris, Lyon and Marseille LiveKit clusters, Paris being the
    default, and return them in that order.
    """
    settings.LIVEKIT_CLUSTERS = json.dumps(
        [livekit_cluster_entry(name) for name in ("paris", "lyon", "marseille")]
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


@pytest.fixture(name="fake_livekit_server")
def fake_livekit_server_fixture():
    """Run a fake LiveKit API on a local port during the test."""
    server = FakeLiveKitServer()
    yield server
    server.close()


@pytest.fixture(name="breaker_clusters")
def breaker_clusters_fixture(settings):
    """
    Enable the circuit breakers of the LiveKit clusters, and return a function
    registering clusters called on an API URL and returning them. Each has a
    name no other test uses: breakers keep their state in the cache, which
    tests running at the same time share. That state is deleted after the test.
    """
    settings.LIVEKIT_BREAKER_ENABLED = True
    names = []

    def register(count=1, *, api_url):
        names.extend(f"breaker-{uuid4().hex[:8]}" for _cluster in range(count))
        settings.LIVEKIT_CLUSTERS = json.dumps(
            [livekit_cluster_entry(name, api_url=api_url) for name in names[-count:]]
        )
        return get_livekit_clusters()

    yield register
    for name in names:
        cache.delete_pattern(f"livekit-breaker_{name}_*")


@pytest.fixture
def refusing_cluster(breaker_clusters, fake_livekit_server):
    """
    Register a LiveKit cluster whose circuit breaker is open, its room service
    failing on the fake LiveKit API, and return it.
    """
    [cluster] = breaker_clusters(api_url=fake_livekit_server.url)
    fake_livekit_server.status = 503
    open_livekit_breaker(cluster)
    return cluster
