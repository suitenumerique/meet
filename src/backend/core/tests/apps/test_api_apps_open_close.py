"""Test the endpoints setting which app a participant has open."""

# pylint: disable=redefined-outer-name,unused-argument

from unittest import mock

from django.contrib.auth.models import AnonymousUser

import pytest
from livekit.api import TwirpError
from rest_framework.test import APIClient

from core import utils
from core.api import throttling
from core.tests.apps.conftest import ROOM

pytestmark = pytest.mark.django_db


def test_api_apps_unknown_app(apps_setting, livekit_client, app_request):
    """An app id the setting does not list is never opened."""
    response = app_request("open", app_id="unknown")

    assert response.status_code == 404
    livekit_client.room.update_participant.assert_not_called()


def test_api_apps_close_dropped_app(
    settings, apps_setting, livekit_client, app_request
):
    """An app dropped from the setting while open still closes."""
    assert app_request("open").status_code == 200
    settings.APPS = {"notes": apps_setting["notes"]}

    response = app_request("close")

    assert response.status_code == 200
    request = livekit_client.room.update_participant.call_args.args[0]
    assert dict(request.attributes) == {"app": ""}


@pytest.mark.parametrize("action, value", [("open", "board"), ("close", "")])
def test_api_apps_writes_callers_attribute(
    apps_setting, livekit_client, app_request, action, value
):
    """Open sets, close clears, the `app` attribute of the token's participant alone."""
    response = app_request(action)

    assert response.status_code == 200
    request = livekit_client.room.update_participant.call_args.args[0]
    assert (request.room, request.identity) == (ROOM, "participant")
    assert dict(request.attributes) == {"app": value}
    # No metadata is sent, never the string "null".
    assert request.metadata == ""
    livekit_client.room.update_room_metadata.assert_not_called()


@pytest.mark.parametrize("action", ["open", "close"])
def test_api_apps_caller_not_in_room(apps_setting, livekit_client, app_request, action):
    """A token whose participant LiveKit does not hold answers not found."""
    livekit_client.room.update_participant.side_effect = TwirpError(
        "not_found", "participant not found", status=404
    )

    response = app_request(action)

    assert response.status_code == 404
    assert response.json() == {"error": "Participant not found"}


def test_api_apps_open_without_publish_grant(apps_setting, livekit_client):
    """A participant the room bars from publishing still opens an app on their stage."""
    token = utils.generate_token(
        room=ROOM, user=AnonymousUser(), participant_id="participant", sources=[]
    )

    response = APIClient().post(
        "/api/v1.0/apps/board/open/", HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}"
    )

    assert response.status_code == 200
    request = livekit_client.room.update_participant.call_args.args[0]
    assert dict(request.attributes) == {"app": "board"}


@pytest.mark.parametrize("action", ["open", "close"])
def test_api_apps_throttled(apps_setting, livekit_client, app_request, action):
    """A participant sending more than the rate allows is answered 429."""
    rates = throttling.AppsParticipantRateThrottle.THROTTLE_RATES
    with mock.patch.dict(rates, {"apps": "3/minute"}):
        statuses = [app_request(action).status_code for _ in range(5)]

    assert statuses == [200, 200, 200, 429, 429]
    assert livekit_client.room.update_participant.call_count == 3


def test_api_apps_throttle_is_per_participant(apps_setting, livekit_client):
    """One participant's requests leave another's within the rate."""
    rates = throttling.AppsParticipantRateThrottle.THROTTLE_RATES
    headers = {
        identity: "X-LiveKit-Token "
        + utils.generate_token(room=ROOM, user=AnonymousUser(), participant_id=identity)
        for identity in ("alice", "bob")
    }

    with mock.patch.dict(rates, {"apps": "1/minute"}):
        statuses = [
            APIClient()
            .post("/api/v1.0/apps/board/open/", HTTP_AUTHORIZATION=headers[identity])
            .status_code
            for identity in ("alice", "bob", "alice")
        ]

    assert statuses == [200, 200, 429]
