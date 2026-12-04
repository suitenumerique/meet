"""Fixtures for the apps endpoints."""

# pylint: disable=redefined-outer-name,no-name-in-module

from unittest import mock

from django.contrib.auth.models import AnonymousUser

import pytest
from livekit.api import ListRoomsResponse
from livekit.protocol.models import Room as LiveKitRoom

from core import utils

BOARD = {
    "label": "Whiteboard",
    "icon": "article",
    "url": "https://board.example.org/#room={room},{key}",
}


@pytest.fixture
def apps_setting(settings):
    """List two apps, the second one serving another origin."""
    settings.APPS = {
        "board": BOARD,
        "notes": {**BOARD, "url": "https://notes.example.org/{room}#{key}"},
    }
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
