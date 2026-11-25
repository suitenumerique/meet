"""Circuit breakers of the LiveKit clusters.

Django calls the room service of a LiveKit cluster to create the LiveKit rooms
it hands out credentials for, and while a cluster hangs, each of these calls
holds a worker until its timeout. Each cluster has a circuit breaker guarding
the calls to its room service, whose state lives in the Django cache, shared by
every process:

- closed, calls go through. LIVEKIT_BREAKER_FAILURE_THRESHOLD failures in a row
  open it, once FAILING_TIMEOUTS * LIVEKIT_API_TIMEOUT_SECONDS passed since
  the earliest of them started: the cluster then still failed a whole timeout
  later, and neither calls timing out together nor a shorter burst of failures,
  as when a LiveKit node crashes, open it. A call fails when it cannot reach the
  cluster, times out, or gets a server error after SLOW_FAILURE_SECONDS: a
  server error answered at once holds no worker, and requests can cause one, as
  a room on a full node does. A 200 resets the count, which any other answer
  leaves as it is. The count is forgotten FAILURES_EXPIRY_SECONDS after its last
  failure.
- open, calls are refused at once with LiveKitClusterUnavailableError, without
  reaching the network, and the cluster receives no new placements. Once
  LIVEKIT_BREAKER_OPEN_SECONDS have passed since it opened, it is half-open.
- half-open, the next call that counts goes through as a probe, while the
  others are still refused. The cluster may receive new placements again,
  except while a call probes it. The breaker closes when the probe gets a 200,
  and opens again when it fails.

Only the calls that need the cluster as a whole count, as failures, as answers
and as probes: CreateRoom, which joins make to ensure a LiveKit room, and the
listing of every LiveKit room, which the reconciliation of placements makes
every minute. The listing probes a half-open cluster even while another call
does, so that a cluster that recovered closes its breaker without joins. The
other calls to the room service are addressed to one LiveKit room or to one
participant, and their failures may tell about that room or participant only:
muting a participant who left is answered with a 503. They are refused while
the breaker is open or half-open, and otherwise go through uncounted.

Calls to the other services of a cluster, such as egress, whose 503 tells that
no egress worker is available rather than that the cluster is down, are neither
counted nor refused.

While the cache cannot be reached, the breakers let every call through and count
nothing.
"""

import functools
import time
from collections.abc import Callable, Iterable
from enum import StrEnum
from logging import Logger, getLogger

from django.conf import settings
from django.core.cache import cache

import aiohttp
from redis.exceptions import RedisError

from .exceptions import LiveKitClusterUnavailableError

logger = getLogger(__name__)

ROOM_SERVICE_PATH = "/twirp/livekit.RoomService"
PROBE_MARGIN_SECONDS = 5
SLOW_FAILURE_SECONDS = 2
FAILURES_EXPIRY_SECONDS = 300
FAILING_TIMEOUTS = 2


class BreakerState(StrEnum):
    """The states of the circuit breaker of a LiveKit cluster."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half-open"


def _log_unreachable_cache(error: RedisError) -> None:
    """Log that the cache holding the circuit breakers cannot be reached."""
    logger.warning(
        "Could not reach the cache holding the circuit breakers of the LiveKit "
        "clusters: they let every call through and count nothing (%s)",
        error,
    )


def _failing_open(function: Callable[..., None]) -> Callable[..., None]:
    """Make a function log and return when the cache cannot be reached."""

    @functools.wraps(function)
    def failing_open(*args, **kwargs) -> None:
        try:
            function(*args, **kwargs)
        except RedisError as error:
            _log_unreachable_cache(error)

    return failing_open


def _opened_at_key(cluster_name: str) -> str:
    """Return the cache key holding when the breaker of a cluster opened."""
    return f"livekit-breaker_{cluster_name}_opened-at"


def _probe_key(cluster_name: str, opened_at: float) -> str:
    """
    Return the cache key a call claims to probe a cluster whose breaker
    opened at `opened_at`.
    """
    return f"livekit-breaker_{cluster_name}_probe_{opened_at!r}"


def _read_opened_at(cluster_names: list[str]) -> dict[str, float]:
    """Return when the circuit breakers of the given LiveKit clusters opened."""
    keys = {_opened_at_key(name): name for name in cluster_names}
    return {keys[key]: value for key, value in cache.get_many(list(keys)).items()}


def _state(opened_at: float | None, now: float) -> BreakerState:
    """Return the state of a breaker open since `opened_at` at now."""
    if opened_at is None:
        return BreakerState.CLOSED
    if now < opened_at + settings.LIVEKIT_BREAKER_OPEN_SECONDS:
        return BreakerState.OPEN
    return BreakerState.HALF_OPEN


def admitting_clusters(cluster_names: Iterable[str]) -> set[str]:
    """
    Return the names of the LiveKit clusters whose circuit
    breaker lets the next call to their room service through.

    Those are the clusters whose breaker is:
    - closed
    - half-open while no call probes them

    Until a probe ends, every other call is refused.
    """
    names = list(cluster_names)
    if not (settings.LIVEKIT_BREAKER_ENABLED and names):
        return set(names)
    try:
        opened_at = _read_opened_at(names)
        now = time.time()
        admitting = set()
        probe_keys = {}
        for name in names:
            state = _state(opened_at.get(name), now)
            if state is BreakerState.CLOSED:
                admitting.add(name)
            elif state is BreakerState.HALF_OPEN:
                probe_keys[_probe_key(name, opened_at[name])] = name
        if probe_keys:
            probing = cache.get_many(list(probe_keys))
            admitting.update(
                name for key, name in probe_keys.items() if key not in probing
            )
    except RedisError as error:
        _log_unreachable_cache(error)
        return set(names)
    return admitting


class LiveKitClusterBreaker:
    """
    The circuit breaker of a LiveKit cluster.

    The Django cache holds how many calls that count failed in a row and when the
    earliest of them started. It also saves when the breaker opened, until it closes.

    When a cluster failed too many calls, its breaker moves to the OPEN state.
    After a while, it automatically transitions to HALF_OPEN and a probe checks
    whether the cluster can be reused safely: a room creation, or the listing of
    the reconciliation cron. If the cluster answers again, the breaker moves from
    half-open to closed.
    """

    def __init__(self, cluster_name: str):
        self.cluster_name = cluster_name
        self.failures_key = f"livekit-breaker_{cluster_name}_failures"
        self.failing_since_key = f"livekit-breaker_{cluster_name}_failing-since"
        self.opened_at_key = _opened_at_key(cluster_name)

    def admit(self, probe_seconds: float, *, forced: bool = False) -> str | None:
        """
        Let a call that counts through, or refuse it.

        A call goes through while the breaker is closed. While it is half-open,
        the first call claims the probe for `probe_seconds` and goes through.
        A forced call claims it even while another call probes the cluster and is used
        chiefly by the reconciliation cron.
        """
        opened_at = cache.get(self.opened_at_key)
        state = _state(opened_at, time.time())
        if state is BreakerState.CLOSED:
            return None
        if state is BreakerState.HALF_OPEN:
            probe_key = _probe_key(self.cluster_name, opened_at)
            if forced:
                cache.set(probe_key, True, timeout=probe_seconds)
                return probe_key
            if cache.add(probe_key, True, timeout=probe_seconds):
                return probe_key
        raise self._refusal()

    @_failing_open
    def require_closed(self) -> None:
        """
        Let a call to the room service that does not count through while
        the breaker is closed.
        """
        opened_at = cache.get(self.opened_at_key)
        if _state(opened_at, time.time()) is not BreakerState.CLOSED:
            raise self._refusal()

    def _refusal(self) -> LiveKitClusterUnavailableError:
        """Return the error raised by a call the breaker refuses."""
        return LiveKitClusterUnavailableError(
            f"LiveKit cluster {self.cluster_name} is unavailable: its circuit "
            "breaker refused the call."
        )

    @_failing_open
    def record_failure(self, probe_key: str | None, started_at: float) -> None:
        """
        Count a failed call issued at `started_at`.

        The circuit breaker opens once LIVEKIT_BREAKER_FAILURE_THRESHOLD calls
        failed in a row, FAILING_TIMEOUTS * LIVEKIT_API_TIMEOUT_SECONDS at least
        after the earliest of them started.

        That span is a safeguard against quick failures opening the breaker: if a
        call gets a 200 during it, the cluster is not quarantined wrongly.
        """
        now = time.time()
        open_seconds = settings.LIVEKIT_BREAKER_OPEN_SECONDS
        if probe_key is not None:
            cache.set(self.opened_at_key, now, timeout=None)
            logger.warning(
                "LiveKit cluster %s failed to answer again: its circuit breaker "
                "opens again for %d s",
                self.cluster_name,
                open_seconds,
            )
            return

        cache.add(self.failures_key, 0, timeout=FAILURES_EXPIRY_SECONDS)
        try:
            failures = cache.incr(self.failures_key)
        except ValueError:
            failures = 1
        failing_since = cache.get(self.failing_since_key)

        if failing_since is None or started_at < failing_since:
            failing_since = started_at
            cache.set(self.failing_since_key, started_at, FAILURES_EXPIRY_SECONDS)

        cache.touch(self.failures_key, FAILURES_EXPIRY_SECONDS)
        cache.touch(self.failing_since_key, FAILURES_EXPIRY_SECONDS)

        if (
            failures >= settings.LIVEKIT_BREAKER_FAILURE_THRESHOLD
            and now - failing_since
            >= FAILING_TIMEOUTS * settings.LIVEKIT_API_TIMEOUT_SECONDS
            and cache.add(self.opened_at_key, now, timeout=None)
        ):
            logger.warning(
                "LiveKit cluster %s failed to answer %d times in a row, for %d s: "
                "its circuit breaker opens for %d s",
                self.cluster_name,
                failures,
                now - failing_since,
                open_seconds,
            )

    @_failing_open
    def record_answer(self, probe_key: str | None) -> None:
        """
        Reset the count of failures after a call that counts got a 200,
        closing the breaker when that call was a probe.
        """
        cache.delete_many([self.failures_key, self.failing_since_key])
        if probe_key is not None and cache.delete(self.opened_at_key):
            logger.info(
                "LiveKit cluster %s answers again: its circuit breaker closes",
                self.cluster_name,
            )

    @staticmethod
    @_failing_open
    def release(probe_key: str | None) -> None:
        """
        Give up the probe of a call that neither failed nor got a 200, for
        the next call to probe the cluster.
        """
        if probe_key is not None:
            cache.delete(probe_key)


def _room_service_method(request: aiohttp.ClientRequest) -> str | None:
    """
    Return the method of the room service of a LiveKit cluster a request
    calls, or None when it calls another service.
    """
    path, _, method = request.url.path.rpartition("/")
    return method if path.endswith(ROOM_SERVICE_PATH) else None


def guard_room_service(
    cluster_name: str, timeout: float, *, reconciling: bool = False
) -> aiohttp.ClientMiddlewareType:
    """
    Return a client middleware putting the calls to the room service of a
    LiveKit cluster under its circuit breaker.

    It must come before the Timeout middleware in order to work properly
    """
    breaker = LiveKitClusterBreaker(cluster_name)
    probe_seconds = timeout + PROBE_MARGIN_SECONDS
    counted = {"CreateRoom", "ListRooms"} if reconciling else {"CreateRoom"}

    async def guard_room_service_request(
        request: aiohttp.ClientRequest, handler: aiohttp.ClientHandlerType
    ) -> aiohttp.ClientResponse:
        method = _room_service_method(request)
        if method is None:
            return await handler(request)
        if method not in counted:
            breaker.require_closed()
            return await handler(request)
        try:
            probe_key = breaker.admit(probe_seconds, forced=method == "ListRooms")
        except RedisError as error:
            _log_unreachable_cache(error)
            return await handler(request)
        started_at = time.time()
        try:
            response = await handler(request)
        except (aiohttp.ClientError, TimeoutError):
            breaker.record_failure(probe_key, started_at)
            raise
        except BaseException:
            breaker.release(probe_key)
            raise
        if response.status == 200:
            breaker.record_answer(probe_key)
        elif (
            response.status >= 500 and time.time() - started_at >= SLOW_FAILURE_SECONDS
        ):
            breaker.record_failure(probe_key, started_at)
        else:
            breaker.release(probe_key)
        return response

    return guard_room_service_request


def log_failed_call(log: Logger, error: BaseException, message: str, *args) -> None:
    """Log that a call to a LiveKit cluster failed with an error."""
    if isinstance(error, LiveKitClusterUnavailableError) or isinstance(
        error.__cause__, LiveKitClusterUnavailableError
    ):
        log.warning(message + ": its circuit breaker refused the call", *args)
    else:
        log.exception(message, *args)
