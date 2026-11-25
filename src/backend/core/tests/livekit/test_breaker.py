"""Unit tests for the circuit breakers of the LiveKit clusters."""

import asyncio
import contextlib
import dataclasses
import json
import logging
import time
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import override_settings

import aiohttp
import pytest
from asgiref.sync import async_to_sync
from freezegun import freeze_time
from livekit.api import (  # pylint: disable=no-name-in-module
    CreateRoomRequest,
    ListEgressRequest,
    ListRoomsRequest,
    MuteRoomTrackRequest,
    TwirpError,
)
from redis.exceptions import ReadOnlyError

from core import utils
from core.livekit import breaker
from core.livekit.breaker import (
    FAILURES_EXPIRY_SECONDS,
    PROBE_MARGIN_SECONDS,
    SLOW_FAILURE_SECONDS,
    LiveKitClusterBreaker,
    admitting_clusters,
)
from core.livekit.clusters import get_livekit_cluster
from core.livekit.exceptions import LiveKitClusterUnavailableError
from core.livekit.placements import PlacementService
from core.services.room_management import RoomManagement
from core.tests.utils import (
    UNREACHABLE_LIVEKIT_URL,
    livekit_cluster_entry,
    open_livekit_breaker,
)

ROOM_SERVICE_PATH = "/twirp/livekit.RoomService"
CALLS = {
    "CreateRoom": lambda client: client.room.create_room(
        CreateRoomRequest(name="my-room")
    ),
    "ListRooms": lambda client: client.room.list_rooms(ListRoomsRequest()),
    "ListRoomsByName": lambda client: client.room.list_rooms(
        ListRoomsRequest(names=["my-room"])
    ),
    "MutePublishedTrack": lambda client: client.room.mute_published_track(
        MuteRoomTrackRequest(
            room="my-room", identity="absent", track_sid="TR_absent", muted=True
        )
    ),
    "Egress": lambda client: client.egress.list_egress(ListEgressRequest()),
}
CREATE_ROOM = ("CreateRoom", {})
COUNTED_CALLS = {
    "CreateRoom": CREATE_ROOM,
    "reconciliation-ListRooms": ("ListRooms", {"reconciling": True}),
}
UNCOUNTED_CALLS = {
    method: (method, {}) for method in ("ListRoomsByName", "MutePublishedTrack")
}
ROOM_SERVICE_CALLS = {**COUNTED_CALLS, **UNCOUNTED_CALLS}


async def acall_livekit(method, cluster=None, **client_options):
    """
    Make the call named in CALLS to a LiveKit cluster once, with a new client
    built for the cluster with these options. Return the error the call
    raised, or None when it got a 200.
    """
    client = utils.create_livekit_client(cluster=cluster, **client_options)
    try:
        await CALLS[method](client)
    except (TwirpError, TimeoutError, aiohttp.ClientError) as error:
        return error
    finally:
        await client.aclose()
    return None


def call_livekit(method, cluster=None, **client_options):
    """Make a call to a LiveKit cluster as acall_livekit, synchronously."""
    return async_to_sync(acall_livekit)(method, cluster, **client_options)


class LiveKitCalls:
    """Calls to a LiveKit cluster on the fake LiveKit API, on a frozen clock."""

    def __init__(self, cluster, server, clock):
        self.cluster = cluster
        self.server = server
        self.clock = clock
        self.breaker = LiveKitClusterBreaker(cluster.name)

    def answered(self, status, seconds=0, call=CREATE_ROOM):
        """
        Make a call answered with `status` once the frozen clock ticked by
        `seconds`, and return the error it raised, or None.
        """
        method, options = call
        self.server.status = status
        self.server.before_answer = lambda: self.clock.tick(timedelta(seconds=seconds))
        return call_livekit(method, self.cluster, **options)

    def timed_out(self, call=CREATE_ROOM):
        """Make a call the client gives up on, and return its error."""
        method, options = call
        self.server.before_answer = None
        self.server.released.clear()
        try:
            return call_livekit(method, self.cluster, timeout=0.2, **options)
        finally:
            self.server.released.set()

    def unreachable(self, call=CREATE_ROOM):
        """Make a call to a port nothing listens on, and return its error."""
        method, options = call
        cluster = dataclasses.replace(self.cluster, api_url=UNREACHABLE_LIVEKIT_URL)
        return call_livekit(method, cluster, **options)

    def opened_at(self):
        """Return when the circuit breaker opened, or None if it is closed."""
        return cache.get(self.breaker.opened_at_key)

    def admitting(self):
        """Return whether the circuit breaker lets the next call through."""
        return admitting_clusters([self.cluster.name]) == {self.cluster.name}


@pytest.fixture(autouse=True)
def api_timeout(settings):
    """
    Give up on calls to LiveKit after 5 s, so that failures in a row open a
    circuit breaker once they span 10 s.
    """
    settings.LIVEKIT_API_TIMEOUT_SECONDS = 5


@pytest.fixture(name="clock")
def clock_fixture():
    """Freeze the clock, asyncio's excepted, and return it."""
    with freeze_time("2026-11-07 12:00:00", real_asyncio=True) as frozen:
        yield frozen


@pytest.fixture(name="cluster")
def cluster_fixture(breaker_clusters, fake_livekit_server):
    """
    Register a LiveKit cluster called on the fake LiveKit API, its circuit
    breaker enabled, and return it.
    """
    [cluster] = breaker_clusters(api_url=fake_livekit_server.url)
    return cluster


@pytest.fixture(name="calls")
def calls_fixture(cluster, fake_livekit_server, clock):
    """Return the calls to the LiveKit cluster, under the frozen clock."""
    return LiveKitCalls(cluster, fake_livekit_server, clock)


def breaker_records(caplog):
    """Return the level and message of each record the breakers logged."""
    return [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name == "core.livekit.breaker"
    ]


async def wait_for_calls(server, count=1):
    """Wait until `count` calls reached the fake LiveKit API, 5 s at most."""
    async with asyncio.timeout(5):
        while len(server.paths) < count:
            await asyncio.sleep(0.01)


def unreachable_cache(settings):
    """
    Return a context in which the Django cache, otherwise as in `settings`,
    calls a port nothing listens on.
    """
    default = {**settings.CACHES["default"], "LOCATION": "redis://127.0.0.1:1/0"}
    return override_settings(CACHES={"default": default})


OUTCOMES = {
    "unreachable": ("failure", LiveKitCalls.unreachable),
    "timeout": ("failure", LiveKitCalls.timed_out),
    "slow-503": (
        "failure",
        lambda calls, call: calls.answered(503, SLOW_FAILURE_SECONDS, call),
    ),
    "fast-503": (
        "neutral",
        lambda calls, call: calls.answered(503, SLOW_FAILURE_SECONDS - 1, call),
    ),
    "slow-404": ("neutral", lambda calls, call: calls.answered(404, 5, call)),
    "slow-200": ("answer", lambda calls, call: calls.answered(200, 5, call)),
}


@pytest.mark.parametrize("outcome", OUTCOMES)
@pytest.mark.parametrize("call", COUNTED_CALLS.values(), ids=COUNTED_CALLS)
def test_breaker_outcomes(call, outcome, calls):
    """
    A call that counts fails when it cannot reach the cluster, times out, or
    gets a server error after SLOW_FAILURE_SECONDS: it adds to the failures in
    a row. A 200 resets them, and any other answer leaves them as they are: a
    client error, or a server error answered at once, as LiveKit answers for a
    room on a full node, holds no worker.
    """
    kind, make_call = OUTCOMES[outcome]
    for _call in range(2):
        calls.answered(503, 6, call)

    make_call(calls, call)
    opened = not calls.admitting()
    if not opened:
        calls.answered(503, SLOW_FAILURE_SECONDS, call)

    assert (opened, not calls.admitting()) == {
        "failure": (True, True),
        "neutral": (False, True),
        "answer": (False, False),
    }[kind]


@pytest.mark.parametrize("opening", ((5, 3, 2, 5), (5, 5, 3, 5), (4, 3, 2, 4)))
def test_breaker_opens(opening, settings, calls, caplog):
    """
    The circuit breaker opens once LIVEKIT_BREAKER_FAILURE_THRESHOLD calls that
    count failed in a row, twice LIVEKIT_API_TIMEOUT_SECONDS at least after the
    earliest of them started, which is logged as a warning: a shorter burst of
    failures, as when a LiveKit node crashes, never opens it.
    """
    timeout, threshold, seconds, failures = opening
    settings.LIVEKIT_API_TIMEOUT_SECONDS = timeout
    settings.LIVEKIT_BREAKER_FAILURE_THRESHOLD = threshold

    admitting = []
    with caplog.at_level(logging.INFO, logger="core.livekit.breaker"):
        for _call in range(failures):
            calls.answered(503, seconds)
            admitting.append(calls.admitting())

    assert admitting == [True] * (failures - 1) + [False]
    assert breaker_records(caplog) == [
        (
            "WARNING",
            f"LiveKit cluster {calls.cluster.name} failed to answer {failures} "
            f"times in a row, for {failures * seconds} s: its circuit breaker "
            "opens for 10 s",
        )
    ]


def test_breaker_opens_from_earliest_start(calls, fake_livekit_server, clock):
    """
    The failures in a row span from the start of the earliest of them, even
    when it ends after the others.
    """
    unreachable = dataclasses.replace(calls.cluster, api_url=UNREACHABLE_LIVEKIT_URL)
    fake_livekit_server.status = 503
    fake_livekit_server.released.clear()

    @async_to_sync
    async def fail_while_calling():
        call = asyncio.create_task(acall_livekit("CreateRoom", calls.cluster))
        await wait_for_calls(fake_livekit_server)
        clock.tick(timedelta(seconds=4))
        for _call in range(2):
            await acall_livekit("CreateRoom", unreachable)
        clock.tick(timedelta(seconds=8))
        admitting = calls.admitting()
        fake_livekit_server.released.set()
        await call
        return admitting

    assert fail_while_calling() is True
    assert not calls.admitting()


def test_breaker_failures_expiry(calls):
    """
    Failures in a row are forgotten FAILURES_EXPIRY_SECONDS after the last of
    them: failures far apart never add up.
    """
    with mock.patch.object(breaker, "FAILURES_EXPIRY_SECONDS", 100):
        calls.answered(503, 6)
    calls.answered(503, 6)

    for key in (calls.breaker.failures_key, calls.breaker.failing_since_key):
        assert 100 < cache.ttl(key) <= FAILURES_EXPIRY_SECONDS


@pytest.mark.parametrize("call", ROOM_SERVICE_CALLS.values(), ids=ROOM_SERVICE_CALLS)
def test_breaker_open(call, cluster, fake_livekit_server):
    """
    While the circuit breaker is open, every call to the room service is
    refused at once with a TimeoutError, without reaching the cluster.
    """
    method, options = call
    open_livekit_breaker(cluster)
    fake_livekit_server.released.clear()

    started = time.monotonic()
    error = call_livekit(method, cluster, timeout=5, **options)

    assert time.monotonic() - started < 2
    assert isinstance(error, LiveKitClusterUnavailableError)
    assert isinstance(error, TimeoutError)
    assert str(error) == (
        f"LiveKit cluster {cluster.name} is unavailable: its circuit breaker "
        "refused the call."
    )
    assert not fake_livekit_server.paths


@pytest.mark.parametrize("call", UNCOUNTED_CALLS.values(), ids=UNCOUNTED_CALLS)
def test_breaker_uncounted_calls(call, calls, fake_livekit_server, clock):
    """
    The other calls to the room service are addressed to one LiveKit room or
    one participant, and their failures may tell about it only, as the 503
    answered when muting a participant who left: they neither count as
    failures nor reset them. While the breaker is half-open, they are refused
    without probing the cluster.
    """
    for _call in range(3):
        calls.answered(503, 6, call)

    assert calls.admitting()

    for _call in range(2):
        calls.answered(503, 6)
    calls.answered(200, 0, call)
    calls.answered(503, SLOW_FAILURE_SECONDS)

    assert not calls.admitting()

    clock.tick(timedelta(seconds=10))
    reached = list(fake_livekit_server.paths)

    assert isinstance(calls.answered(200, 0, call), LiveKitClusterUnavailableError)
    assert fake_livekit_server.paths == reached
    assert calls.admitting()


def test_breaker_api_url_path(breaker_clusters, fake_livekit_server):
    """
    The calls to the room service of a LiveKit cluster reached at a path of its
    API URL, as behind a reverse proxy, go through its circuit breaker too.
    """
    [cluster] = breaker_clusters(api_url=f"{fake_livekit_server.url}/livekit")
    open_livekit_breaker(cluster)

    error = call_livekit("CreateRoom", cluster)

    assert isinstance(error, LiveKitClusterUnavailableError)
    assert not fake_livekit_server.paths


UNGUARDED_CALLS = {
    "egress": lambda cluster: call_livekit("Egress", cluster),
    "custom-configuration": lambda cluster: call_livekit(
        "CreateRoom", custom_configuration=utils.livekit_api_configuration(cluster)
    ),
}


@pytest.mark.parametrize("unguarded", UNGUARDED_CALLS)
def test_breaker_unguarded_calls(unguarded, calls, fake_livekit_server):
    """
    Calls to the other services of a LiveKit cluster, and the calls of a client
    built from a custom configuration, as the egress worker builds one, are
    neither counted nor refused: egress answers 503 when no egress worker is
    available, which does not tell that the cluster is down.
    """
    call = UNGUARDED_CALLS[unguarded]
    fake_livekit_server.status = 503
    fake_livekit_server.before_answer = lambda: calls.clock.tick(timedelta(seconds=6))

    errors = [call(calls.cluster) for _call in range(4)]

    assert calls.admitting()

    open_livekit_breaker(calls.cluster)
    errors.append(call(calls.cluster))

    assert [error.status for error in errors] == [503] * 5
    assert len(fake_livekit_server.paths) == 5


@pytest.mark.parametrize("outcome", OUTCOMES)
def test_breaker_probe(outcome, settings, calls, caplog):
    """
    LIVEKIT_BREAKER_OPEN_SECONDS after it opened, the circuit breaker is
    half-open, and the next call that counts probes the cluster. A probe that
    fails opens the breaker again, which is logged as a warning, and one that
    gets a 200 closes it. Any other outcome tells nothing about the cluster:
    the breaker stays half-open, and the next call probes the cluster.
    """
    settings.LIVEKIT_BREAKER_OPEN_SECONDS = 20
    kind, make_call = OUTCOMES[outcome]
    name = calls.cluster.name
    open_livekit_breaker(calls.cluster)
    opened_at = calls.opened_at()
    calls.clock.tick(timedelta(seconds=19))
    still_open = not calls.admitting()
    calls.clock.tick(timedelta(seconds=1))

    with caplog.at_level(logging.INFO, logger="core.livekit.breaker"):
        make_call(calls, CREATE_ROOM)

    records = {
        "failure": [
            (
                "WARNING",
                f"LiveKit cluster {name} failed to answer again: its circuit "
                "breaker opens again for 20 s",
            )
        ],
        "answer": [
            (
                "INFO",
                f"LiveKit cluster {name} answers again: its circuit breaker closes",
            )
        ],
        "neutral": [],
    }
    assert still_open
    assert (calls.opened_at(), calls.admitting()) == {
        "failure": (time.time(), False),
        "answer": (None, True),
        "neutral": (opened_at, True),
    }[kind]
    assert breaker_records(caplog) == records[kind]


def test_breaker_cancelled_probe(calls, fake_livekit_server, clock):
    """
    A probe cancelled before the cluster answered, which tells nothing about
    the cluster, lets the next call probe it at once.
    """
    open_livekit_breaker(calls.cluster)
    clock.tick(timedelta(seconds=10))
    fake_livekit_server.released.clear()

    @async_to_sync
    async def cancel_probe_then_call():
        probe = asyncio.create_task(acall_livekit("CreateRoom", calls.cluster))
        await wait_for_calls(fake_livekit_server)
        probe.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await probe
        fake_livekit_server.released.set()
        return await acall_livekit("CreateRoom", calls.cluster, timeout=1)

    assert cancel_probe_then_call() is None
    assert calls.opened_at() is None
    assert fake_livekit_server.paths == [f"{ROOM_SERVICE_PATH}/CreateRoom"] * 2


def test_breaker_probe_in_flight(settings, calls, fake_livekit_server, caplog):
    """
    A call probing the cluster claims its turn for the timeout of its client
    and PROBE_MARGIN_SECONDS more: should it never end, another call may probe
    the cluster then. Until then, the other calls are refused at once and the
    cluster receives no new placements. The reconciliation lists its LiveKit
    rooms all the same, which probes it too: a cluster that recovered closes
    its breaker without joins.
    """
    cluster = calls.cluster
    open_livekit_breaker(cluster)
    calls.clock.tick(timedelta(seconds=10))
    fake_livekit_server.released.clear()

    @async_to_sync
    async def call_while_probing():
        probe = asyncio.create_task(acall_livekit("CreateRoom", cluster))
        await wait_for_calls(fake_livekit_server)
        claims = cache.keys(f"livekit-breaker_{cluster.name}_probe_*")
        ttls = [cache.ttl(claim) for claim in claims]
        refused = [
            await acall_livekit(method, cluster, timeout=1)
            for method in ("CreateRoom", "MutePublishedTrack")
        ]
        admitting = calls.admitting()
        listing = asyncio.create_task(RoomManagement.list_rooms(cluster))
        await wait_for_calls(fake_livekit_server, 2)
        fake_livekit_server.released.set()
        return ttls, refused, admitting, await listing, await probe

    with caplog.at_level(logging.INFO, logger="core.livekit.breaker"):
        [ttl], refused, admitting, listed, probe = call_while_probing()

    timeout = settings.LIVEKIT_API_TIMEOUT_SECONDS
    assert timeout < ttl <= timeout + PROBE_MARGIN_SECONDS
    for error in refused:
        assert isinstance(error, LiveKitClusterUnavailableError)
    assert not admitting
    assert listed == []
    assert probe is None
    assert calls.opened_at() is None
    assert sorted(fake_livekit_server.paths) == [
        f"{ROOM_SERVICE_PATH}/CreateRoom",
        f"{ROOM_SERVICE_PATH}/ListRooms",
    ]
    assert breaker_records(caplog) == [
        (
            "INFO",
            f"LiveKit cluster {cluster.name} answers again: its circuit breaker closes",
        )
    ]


def test_breaker_per_cluster(breaker_clusters, fake_livekit_server, clock):
    """
    Each LiveKit cluster has its own circuit breaker. A client built without
    cluster nor custom configuration calls the default cluster, through its
    breaker.
    """
    default, other = breaker_clusters(2, api_url=fake_livekit_server.url)
    fake_livekit_server.status = 503
    fake_livekit_server.before_answer = lambda: clock.tick(timedelta(seconds=6))

    for _call in range(3):
        call_livekit("CreateRoom")

    assert admitting_clusters([default.name, other.name]) == {other.name}
    assert isinstance(call_livekit("CreateRoom"), LiveKitClusterUnavailableError)
    assert call_livekit("CreateRoom", other).status == 503


def test_breaker_admitting_clusters(breaker_clusters, clock):
    """
    Clusters admit calls while their circuit breaker is closed, or half-open
    and no call probes them, which is read from the cache in one call, one more
    when a breaker is half-open, and none for no cluster.
    """
    clusters = breaker_clusters(4, api_url=UNREACHABLE_LIVEKIT_URL)
    names = [cluster.name for cluster in clusters]
    closed, opened, half_opened, probed = clusters

    open_livekit_breaker(half_opened)
    open_livekit_breaker(probed)
    clock.tick(timedelta(seconds=10))
    open_livekit_breaker(opened)
    probe_key = LiveKitClusterBreaker(probed.name).admit(probe_seconds=5)

    with mock.patch.object(breaker, "cache", wraps=cache) as breaker_cache:
        while_probing = admitting_clusters(names)
        assert len(breaker_cache.mock_calls) == 2
        assert admitting_clusters([closed.name, opened.name]) == {closed.name}
        assert len(breaker_cache.mock_calls) == 3
        assert admitting_clusters([]) == set()
        assert len(breaker_cache.mock_calls) == 3

    LiveKitClusterBreaker.release(probe_key)

    assert probe_key is not None
    assert while_probing == {closed.name, half_opened.name}
    assert admitting_clusters(names) == {closed.name, half_opened.name, probed.name}


@pytest.mark.parametrize("call", ROOM_SERVICE_CALLS.values(), ids=ROOM_SERVICE_CALLS)
def test_breaker_unreachable_cache(
    call, cluster, fake_livekit_server, settings, caplog
):
    """
    While the cache cannot be reached, every cluster admits calls, even one
    whose circuit breaker opened, and calls go through uncounted.
    """
    method, options = call
    open_livekit_breaker(cluster)

    with unreachable_cache(settings):
        admitting = admitting_clusters([cluster.name])
        error = call_livekit(method, cluster, **options)

    assert admitting == {cluster.name}
    assert error is None
    assert len(fake_livekit_server.paths) == 1
    assert [level for level, _ in breaker_records(caplog)] == ["WARNING"] * 2


@pytest.mark.parametrize("outcome", OUTCOMES.values(), ids=OUTCOMES)
def test_breaker_read_only_cache(outcome, calls, caplog):
    """
    While the cache answers reads but refuses writes, as a read-only replica
    does, a call gets its own answer or error, and counts nothing.
    """
    kind, make_call = outcome

    with mock.patch.object(breaker, "cache", wraps=cache) as breaker_cache:
        for write in ("add", "set", "incr", "touch", "delete", "delete_many"):
            getattr(breaker_cache, write).side_effect = ReadOnlyError("READONLY")
        error = make_call(calls, CREATE_ROOM)

    assert (error is None) == (kind == "answer")
    assert cache.get(calls.breaker.failures_key) is None
    warnings = 0 if kind == "neutral" else 1
    assert [level for level, _ in breaker_records(caplog)] == ["WARNING"] * warnings


@pytest.mark.django_db
def test_breaker_disabled(settings, fake_livekit_server, clock):
    """
    While LIVEKIT_BREAKER_ENABLED is off, calls are never refused and every
    cluster receives new placements, without the cache being accessed at all.
    """
    settings.LIVEKIT_BREAKER_ENABLED = False
    settings.LIVEKIT_CLUSTERS = json.dumps(
        [livekit_cluster_entry("paris", api_url=fake_livekit_server.url)]
    )
    cluster = get_livekit_cluster("paris")
    fake_livekit_server.status = 503
    fake_livekit_server.before_answer = lambda: clock.tick(timedelta(seconds=6))

    with mock.patch.object(breaker, "cache") as breaker_cache:
        errors = [call_livekit("CreateRoom", cluster) for _call in range(5)]
        candidates = PlacementService.candidates()

    assert [error.status for error in errors] == [503] * 5
    assert len(fake_livekit_server.paths) == 5
    assert candidates == (cluster,)
    assert not breaker_cache.mock_calls
