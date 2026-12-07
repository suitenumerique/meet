"""Test the endpoint handing out an app's link, and the token every apps action needs."""

# pylint: disable=redefined-outer-name,unused-argument

import base64
import re
from uuid import uuid4

import pytest
from livekit.api import TwirpError
from rest_framework.test import APIClient

from core.factories import UserFactory
from core.tests.apps.conftest import ROOM

pytestmark = pytest.mark.django_db

BOARD_LINK = re.compile(
    r"^https://board\.example\.org/#room=(?P<room>[A-Za-z0-9_-]+),"
    r"(?P<key>[A-Za-z0-9_-]+)$"
)


def session_client():
    """Return a client signed in with a session and no LiveKit token."""
    client = APIClient()
    client.force_login(UserFactory())
    return client


@pytest.mark.parametrize("make_client", [APIClient, session_client])
@pytest.mark.parametrize("action", ["link", "open", "close"])
def test_api_apps_without_token(apps_setting, livekit_client, make_client, action):
    """A request carrying no LiveKit token is refused and asks LiveKit nothing."""
    client = make_client()
    send = client.get if action == "link" else client.post

    response = send(f"/api/v1.0/apps/board/{action}/")

    assert response.status_code == 403
    livekit_client.room.list_rooms.assert_not_called()
    livekit_client.room.update_participant.assert_not_called()


@pytest.mark.parametrize("action", ["link", "open", "close"])
def test_api_apps_connection_test_token(apps_setting, livekit_client, settings, action):
    """The token the diagnostics endpoint signs for anyone opens no app."""
    settings.CONNECTION_TEST_ENABLED = True
    settings.CELERY_ENABLED = False
    diagnostics = APIClient().post("/api/v1.0/diagnostics/connection/").json()
    token = diagnostics["livekit"]["token"]
    client = APIClient()
    send = client.get if action == "link" else client.post

    response = send(
        f"/api/v1.0/apps/board/{action}/",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == 403
    livekit_client.room.list_rooms.assert_not_called()
    livekit_client.room.update_participant.assert_not_called()


@pytest.mark.parametrize("action", ["link", "open", "close"])
def test_api_apps_unregistered_room_named_like_connection_test(
    apps_setting, livekit_client, settings, action
):
    """A meeting in an unregistered room whose slug merely starts with the
    connection-test prefix is still a meeting, and reaches every app."""
    settings.ALLOW_UNREGISTERED_ROOMS = True
    settings.CONNECTION_TEST_ROOM_PREFIX = "connection-test"
    joined = (
        APIClient()
        .post(
            "/api/v1.0/rooms/connection-test-standup/join/",
            {"username": "alice"},
            format="json",
        )
        .json()
    )
    assert joined["livekit"]["room"] == "connection-test-standup"
    client = APIClient()
    send = client.get if action == "link" else client.post

    response = send(
        f"/api/v1.0/apps/board/{action}/",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {joined['livekit']['token']}",
    )

    assert response.status_code == 200


def test_api_apps_link_unknown_app(apps_setting, livekit_client, app_request):
    """An app id the setting does not list answers not found."""
    response = app_request("link", app_id="unknown")

    assert response.status_code == 404
    livekit_client.room.list_rooms.assert_not_called()


@pytest.mark.parametrize(
    "app_id, status", [("white_board-2", 200), ("board.v2", 404), ("board~2", 404)]
)
def test_api_apps_link_routes_valid_ids_only(
    apps_setting, livekit_client, app_request, app_id, status
):
    """The route takes the ids APPS validation accepts, and no other id.

    DRF's default lookup already refuses a dot, so board~2 is the case only
    lookup_value_regex refuses.
    """
    apps_setting[app_id] = apps_setting["board"]

    assert app_request("link", app_id=app_id).status_code == status


def test_api_apps_link_room_not_live(apps_setting, livekit_client, app_request):
    """A room with no meeting running gets no link."""
    livekit_client.live_room = None
    # LiveKit answers a closed room's participant lookup as a missing participant.
    livekit_client.room.get_participant.side_effect = TwirpError(
        "not_found", "participant does not exist", status=404
    )

    response = app_request("link")

    assert response.status_code == 409


def test_api_apps_link_reads_room_from_token(apps_setting, livekit_client, app_request):
    """LiveKit is asked about the room the token names."""
    app_request("link")

    request = livekit_client.room.list_rooms.call_args.args[0]
    assert list(request.names) == [ROOM]


def test_api_apps_link_caller_not_in_room(apps_setting, livekit_client, app_request):
    """A token whose participant LiveKit does not hold gets no link."""
    livekit_client.room.get_participant.side_effect = TwirpError(
        "not_found", "participant not found", status=404
    )

    response = app_request("link")

    assert response.status_code == 404
    assert "url" not in response.json()
    request = livekit_client.room.get_participant.call_args.args[0]
    assert (request.room, request.identity) == (ROOM, "participant")


def test_api_apps_link_fills_pattern(apps_setting, livekit_client, app_request):
    """The key secret is 16 bytes, the room secret 20, and the two differ."""
    response = app_request("link")

    assert response.status_code == 200
    match = BOARD_LINK.match(response.json()["url"])
    assert match
    key_secret = base64.urlsafe_b64decode(match["key"] + "==")
    room_secret = base64.urlsafe_b64decode(match["room"] + "=")
    assert len(key_secret) == 16
    assert len(room_secret) == 20
    assert room_secret[:16] != key_secret


def test_api_apps_link_same_meeting_same_link(
    apps_setting, livekit_client, app_request
):
    """Two people in the same meeting get the same link."""
    first = app_request("link").json()

    assert app_request("link").json() == first


@pytest.mark.parametrize("change", ["meeting", "room", "app"])
def test_api_apps_link_differs(apps_setting, livekit_client, app_request, change):
    """A new meeting of the room, another room or another app gets new secrets."""
    first = BOARD_LINK.match(app_request("link").json()["url"])

    second_request = {}
    if change == "meeting":
        livekit_client.live_room.sid = "RM_second"
    elif change == "room":
        second_request["room_name"] = str(uuid4())
    else:
        second_request["app_id"] = "notes"
    second = BOARD_LINK.match(app_request("link", **second_request).json()["url"])

    assert first["room"] != second["room"]
    assert first["key"] != second["key"]
