"""Test the endpoints setting which app a participant has open."""

# pylint: disable=redefined-outer-name,unused-argument

import pytest
from livekit.api import TwirpError

from core.tests.apps.conftest import ROOM

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("action", ["open", "close"])
def test_api_apps_unknown_app(apps_setting, livekit_client, app_request, action):
    """An app id the setting does not list writes nothing."""
    response = app_request(action, app_id="unknown")

    assert response.status_code == 404
    livekit_client.room.update_participant.assert_not_called()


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
