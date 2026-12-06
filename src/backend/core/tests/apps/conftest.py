"""Fixtures for the apps endpoints."""

# pylint: disable=redefined-outer-name,no-name-in-module

from unittest import mock
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser

import pytest
from livekit.api import ListRoomsResponse
from livekit.protocol.models import Room as LiveKitRoom
from rest_framework.test import APIClient

from core import utils

ROOM = str(uuid4())
BOARD = {
    "label": "Whiteboard",
    "icon": "article",
    "url": "https://board.example.org/#room={room},{key}",
}


@pytest.fixture(autouse=True)
def isolated_throttle_cache(settings):
    """Give each test a cache of its own, so the throttle history of the one
    participant every test names never leaks from one test to the next."""
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": str(uuid4()),
        }
    }


@pytest.fixture
def apps_setting(settings):
    """List two apps under the same link pattern."""
    settings.APPS = {"board": BOARD, "notes": {**BOARD}}
    return settings.APPS


@pytest.fixture
def livekit_client():
    """Answer LiveKit calls with `client.live_room`, set to None for no live room."""
    with mock.patch("core.utils.create_livekit_client") as create_client:
        client = mock.AsyncMock()
        client.live_room = LiveKitRoom(sid="RM_first", metadata="{}")
        client.room.list_rooms.side_effect = lambda request: ListRoomsResponse(
            rooms=[] if client.live_room is None else [client.live_room]
        )
        create_client.return_value = client
        yield client


@pytest.fixture
def livekit_token_header():
    """Return a factory of Authorization headers carrying a LiveKit token for a room."""

    def make(room_name):
        token = utils.generate_token(
            room=room_name, user=AnonymousUser(), participant_id="participant"
        )
        return f"X-LiveKit-Token {token}"

    return make


@pytest.fixture
def app_request(livekit_token_header):
    """Return a function sending an apps action with a LiveKit token for a room."""

    def send(action, app_id="board", room_name=ROOM):
        method = APIClient().get if action == "link" else APIClient().post
        return method(
            f"/api/v1.0/apps/{app_id}/{action}/",
            HTTP_AUTHORIZATION=livekit_token_header(room_name),
        )

    return send
