"""Test the endpoint handing out an app's link for the caller's meeting."""

# pylint: disable=redefined-outer-name,unused-argument

import base64
import re
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from core.factories import UserFactory

pytestmark = pytest.mark.django_db

ROOM = str(uuid4())
BOARD_LINK = re.compile(
    r"^https://board\.example\.org/#room=(?P<room>[A-Za-z0-9_-]+),"
    r"(?P<key>[A-Za-z0-9_-]+)$"
)


def get_link(livekit_token_header, app_id="board", room_name=ROOM):
    """Request the app's link with a LiveKit token for the room."""
    return APIClient().get(
        f"/api/v1.0/apps/{app_id}/link/",
        HTTP_AUTHORIZATION=livekit_token_header(room_name),
    )


def anonymous_client():
    """Return a client carrying nothing."""
    return APIClient()


def session_client():
    """Return a client signed in with a session and no LiveKit token."""
    client = APIClient()
    client.force_login(UserFactory())
    return client


@pytest.mark.parametrize("make_client", [anonymous_client, session_client])
def test_api_apps_link_without_token(apps_setting, livekit_client, make_client):
    """A request carrying no LiveKit token gets no link and asks LiveKit nothing."""
    response = make_client().get("/api/v1.0/apps/board/link/")

    assert response.status_code == 403
    livekit_client.room.list_rooms.assert_not_called()


def test_api_apps_link_unknown_app(apps_setting, livekit_client, livekit_token_header):
    """An app id the setting does not list answers not found."""
    response = get_link(livekit_token_header, app_id="unknown")

    assert response.status_code == 404
    livekit_client.room.list_rooms.assert_not_called()


@pytest.mark.parametrize(
    "app_id, status", [("white_board-2", 200), ("board.v2", 404), ("board~2", 404)]
)
def test_api_apps_link_routes_valid_ids_only(
    apps_setting, livekit_client, livekit_token_header, app_id, status
):
    """The route takes the ids APPS validation accepts, and no other id.

    DRF's default lookup already refuses a dot, so board~2 is the case only
    lookup_value_regex refuses.
    """
    apps_setting[app_id] = apps_setting["board"]

    assert get_link(livekit_token_header, app_id=app_id).status_code == status


def test_api_apps_link_room_not_live(
    apps_setting, livekit_client, livekit_token_header
):
    """A room with no meeting running gets no link."""
    livekit_client.live_room = None

    response = get_link(livekit_token_header)

    assert response.status_code == 409


def test_api_apps_link_reads_room_from_token(
    apps_setting, livekit_client, livekit_token_header
):
    """LiveKit is asked about the room the token names."""
    get_link(livekit_token_header)

    request = livekit_client.room.list_rooms.call_args.args[0]
    assert list(request.names) == [ROOM]


def test_api_apps_link_fills_pattern(
    apps_setting, livekit_client, livekit_token_header
):
    """The key secret is 16 bytes, the room secret 20, and the two differ."""
    response = get_link(livekit_token_header)

    assert response.status_code == 200
    match = BOARD_LINK.match(response.json()["url"])
    assert match
    key_secret = base64.urlsafe_b64decode(match["key"] + "==")
    room_secret = base64.urlsafe_b64decode(match["room"] + "=")
    assert len(key_secret) == 16
    assert len(room_secret) == 20
    assert room_secret[:16] != key_secret


def test_api_apps_link_same_meeting_same_link(
    apps_setting, livekit_client, livekit_token_header
):
    """Two people in the same meeting get the same link."""
    first = get_link(livekit_token_header).json()

    assert get_link(livekit_token_header).json() == first


@pytest.mark.parametrize("change", ["meeting", "room", "app"])
def test_api_apps_link_differs(
    apps_setting, livekit_client, livekit_token_header, change
):
    """A new meeting of the room, another room or another app gets new secrets."""
    apps_setting["notes"] = {**apps_setting["board"]}
    first = BOARD_LINK.match(get_link(livekit_token_header).json()["url"])

    second_request = {}
    if change == "meeting":
        livekit_client.live_room.sid = "RM_second"
    elif change == "room":
        second_request["room_name"] = str(uuid4())
    else:
        second_request["app_id"] = "notes"
    second = BOARD_LINK.match(
        get_link(livekit_token_header, **second_request).json()["url"]
    )

    assert first["room"] != second["room"]
    assert first["key"] != second["key"]
