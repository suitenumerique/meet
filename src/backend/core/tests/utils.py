"""Shared helpers for tests in the Meet core application"""

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from unittest import mock

from django.conf import settings
from django.db.models import QuerySet

import jwt
from livekit.api import AccessToken
from livekit.protocol.models import Room as LiveKitRoom  # pylint: disable=E0611

from core.factories import ApplicationFactory
from core.models import ApplicationScope

CREATED_LIVEKIT_ROOM_SID = "RM_created"
CREATED_LIVEKIT_ROOM_TIME_MS = 1_763_550_000_123
LAZY_JOIN = {"ensure_room": False}


def livekit_room(
    sid=CREATED_LIVEKIT_ROOM_SID,
    *,
    creation_time_ms=CREATED_LIVEKIT_ROOM_TIME_MS,
    name="",
):
    """Return a LiveKit room as a LiveKit cluster describes it.

    It has this SID, and was created at CREATED_LIVEKIT_ROOM_TIME_MS unless
    told otherwise, 0 standing for an unknown creation time.
    """
    return LiveKitRoom(sid=sid, name=name, creation_time_ms=creation_time_ms)


def reporting(failure, sid="RM_failed"):
    """Return the payload of a frontend reporting a LiveKit room that failed it."""
    return {"ensure_room": False, "failure": failure, "failed_room_sid": sid}


def changing_after_reads(change, *, every=False):
    """Patch reading the first object a query finds, for a change to happen
    right after the first read, or after every read."""
    first = QuerySet.first
    reads = []

    def read(queryset):
        found = first(queryset)
        if every or not reads:
            change()
        reads.append(found)
        return found

    return mock.patch.object(QuerySet, "first", autospec=True, side_effect=read)


def live_room_client():
    """Return a LiveKit client mock on which the room is live, without metadata."""
    client = mock.AsyncMock()
    client.room.list_rooms.return_value = mock.Mock(rooms=[mock.Mock(metadata="")])
    return client


def cleaned_up(room_cleanup):
    """Return the ids of the rooms whose two caches were cleared, in order."""
    clear_presence, clear_lobby = room_cleanup
    assert clear_lobby.call_args_list == clear_presence.call_args_list
    return [room_id for (room_id,), _kwargs in clear_presence.call_args_list]


def generate_user_access_token(user, application=None, **overrides):
    """Generate a valid user access JWT signed with the token secret.

    Claims can be overridden through keyword arguments; passing None for a
    claim removes it from the payload.
    """
    now = datetime.now(timezone.utc)

    if application is None:
        application = ApplicationFactory(scopes=[ApplicationScope.USERS_SESSION])

    payload = {
        "iss": settings.USER_ACCESS_TOKEN_ISSUER,
        "aud": settings.USER_ACCESS_TOKEN_AUDIENCE,
        "iat": now,
        "exp": now + timedelta(seconds=settings.USER_ACCESS_TOKEN_TTL),
        "user_id": str(user.id),
        "token_type": settings.USER_ACCESS_TOKEN_TYPE_CLAIM,
        "client_id": application.client_id,
        "scope": "user:access",
    }
    payload.update(overrides)
    payload = {key: value for key, value in payload.items() if value is not None}

    return jwt.encode(
        payload,
        settings.USER_ACCESS_TOKEN_SECRET_KEY,
        algorithm=settings.USER_ACCESS_TOKEN_ALG,
    )


def random_remote_addr():
    """Return a random private source IP.

    A fresh IP per client isolates its anonymous throttle history, both
    between tests and between test runs.
    """
    # `secrets` rather than `random`: the global random module is seeded
    # deterministically by the factories, its sequence repeats across runs.
    return (
        f"10.{secrets.randbelow(256)}.{secrets.randbelow(256)}"
        f".{secrets.randbelow(254) + 1}"
    )


def livekit_cluster_entry(name, **overrides):
    """Describe a LiveKit cluster as an entry of LIVEKIT_CLUSTERS.

    Each cluster gets its own API key, and a secret long enough to sign tokens.
    """
    return {
        "name": name,
        "url": f"wss://{name}.livekit.test",
        "api_key": f"key-{name}",
        "api_secret": f"secret-{name}-padded-for-minimum-len!-livekit",
        **overrides,
    }


def livekit_webhook_token(body, api_key, api_secret):
    """Return the token a LiveKit cluster sends with a webhook body.

    It is signed with this API key and secret, and holds the body's SHA-256.
    """
    token = AccessToken(api_key, api_secret)
    token.claims.sha256 = base64.b64encode(
        hashlib.sha256(body.encode()).digest()
    ).decode()
    return token.to_jwt()


def transit_code_target(code):
    """Return the audit target of a code: its SHA-256, never the code itself."""
    return {
        "id": hashlib.sha256(code.encode("utf-8")).hexdigest(),
        "sub_type": "transit_code",
    }
