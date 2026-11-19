"""
Test rooms API endpoints in the Meet core app: lobby functionality.
"""

# pylint: disable=W0621,W0613,W0212,too-many-lines
import json
import uuid
from unittest import mock

from django.conf import settings
from django.core import signing
from django.core.cache import cache

import jwt
import pytest
from freezegun import freeze_time
from rest_framework.test import APIClient

from ... import utils
from ...factories import RoomFactory, UserFactory
from ...livekit.exceptions import LiveKitRoomCreationError
from ...models import Placement, RoomAccessLevel
from ...services.lobby import LobbyService
from ..utils import CREATED_LIVEKIT_ROOM_SID, LAZY_JOIN, random_remote_addr, reporting

pytestmark = pytest.mark.django_db


def _lobby_signer():
    """Use the polling credential's dedicated signing namespace."""
    return signing.Signer(salt="core.lobby.participant")


# Tests for request_entry endpoint


@freeze_time("2025-01-01 10:00:00")
def test_request_entry_anonymous(settings):
    """Anonymous users should be allowed to request entry to a room."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    # Lobby cache should be empty before the request
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not lobby_keys

    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user"},
        )

    assert response.status_code == 200

    # The participant identifier is returned in the response body; no
    # cookie is involved anymore
    assert not response.cookies
    participant_id = response.json()["id"]

    # Verify response content matches expected structure and values
    assert response.json() == {
        "id": participant_id,
        "username": "test_user",
        "status": "waiting",
        "color": "mocked-color",
        "entered_at": "2025-01-01T10:00:00+00:00",
        "livekit": None,
    }

    # Verify a participant was stored in cache
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert len(lobby_keys) == 1

    # Verify participant data was correctly stored in cache
    raw_id = _lobby_signer().unsign(participant_id)
    participant_data = cache.get(f"mocked-cache-prefix_{room.id!s}_{raw_id}")
    assert participant_data.get("username") == "test_user"


@freeze_time("2025-01-01 10:00:00")
def test_request_entry_authenticated_user(settings):
    """Authenticated users should be allowed to request entry."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    client = APIClient()
    client.force_login(user)

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    # Lobby cache should be empty before the request
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not lobby_keys

    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user"},
        )

    assert response.status_code == 200

    # The participant identifier is returned in the response body; no
    # cookie is involved anymore
    assert not response.cookies
    participant_id = response.json()["id"]

    # Verify response content matches expected structure and values
    assert response.json() == {
        "id": participant_id,
        "username": "test_user",
        "status": "waiting",
        "color": "mocked-color",
        "entered_at": "2025-01-01T10:00:00+00:00",
        "livekit": None,
    }

    # Verify a participant was stored in cache
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert len(lobby_keys) == 1

    # Verify participant data was correctly stored in cache
    raw_id = _lobby_signer().unsign(participant_id)
    participant_data = cache.get(f"mocked-cache-prefix_{room.id!s}_{raw_id}")
    assert participant_data.get("username") == "test_user"


@freeze_time("2025-01-01 10:00:00")
def test_request_entry_with_existing_participants(settings):
    """Anonymous users should be allowed to request entry to a room with existing participants."""
    # Create a restricted access room
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    # Configure test settings for cookies and cache
    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    # Add two participants already waiting in the lobby
    cache.set(
        f"mocked-cache-prefix_{room.id}_2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
        {
            "id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
            "username": "user1",
            "status": "waiting",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )
    cache.set(
        f"mocked-cache-prefix_{room.id}_f4ca3ab8a6c04ad88097b8da33f60f10",
        {
            "id": "f4ca3ab8a6c04ad88097b8da33f60f10",
            "username": "user2",
            "status": "accepted",
            "color": "#654321",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )

    # Verify two participants are in the lobby before the request
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert len(lobby_keys) == 2

    # Mock external service calls to isolate the test
    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        # Make request as a new anonymous user
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user"},
        )

    # Verify successful response
    assert response.status_code == 200

    # The participant identifier is returned in the response body; no
    # cookie is involved anymore
    assert not response.cookies
    participant_id = response.json()["id"]

    # Verify response content matches expected structure and values
    assert response.json() == {
        "id": participant_id,
        "username": "test_user",
        "entered_at": "2025-01-01T10:00:00+00:00",
        "status": "waiting",
        "color": "mocked-color",
        "livekit": None,
    }

    # Verify now three participants are in the lobby cache
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert len(lobby_keys) == 3

    # Verify the new participant data was correctly stored in cache
    raw_id = _lobby_signer().unsign(participant_id)
    participant_data = cache.get(f"mocked-cache-prefix_{room.id!s}_{raw_id}")
    assert participant_data.get("username") == "test_user"


@freeze_time("2025-01-01 10:00:00")
def test_request_entry_public_room(settings):
    """Entry requests to public rooms should return ACCEPTED status with LiveKit config."""
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    client = APIClient()

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    # Lobby cache should be empty before the request
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not lobby_keys

    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch(
            "core.services.lobby.uuid.uuid4",
            return_value="2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
        ),
        mock.patch.object(
            utils, "generate_livekit_config", return_value={"token": "test-token"}
        ),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user"},
        )

    assert response.status_code == 200

    # Verify response content matches expected structure and values
    assert response.json() == {
        "id": _lobby_signer().sign("2f7f162f-e7d1-421b-90e7-02bfbfbf8def"),
        "username": "test_user",
        "entered_at": "2025-01-01T10:00:00+00:00",
        "status": "accepted",
        "color": "mocked-color",
        "livekit": {"token": "test-token"},
    }

    assert not cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not LobbyService()._index_members(room.id)


@freeze_time("2025-01-01 10:00:00")
def test_request_entry_authenticated_user_public_room(settings):
    """While authenticated, entry request to public rooms should get accepted."""
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    user = UserFactory()
    client = APIClient()
    client.force_login(user)

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    # Lobby cache should be empty before the request
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not lobby_keys

    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch(
            "core.services.lobby.uuid.uuid4",
            return_value="2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
        ),
        mock.patch.object(
            utils, "generate_livekit_config", return_value={"token": "test-token"}
        ),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user"},
        )

    assert response.status_code == 200

    # Verify response content matches expected structure and values
    assert response.json() == {
        "id": _lobby_signer().sign("2f7f162f-e7d1-421b-90e7-02bfbfbf8def"),
        "username": "test_user",
        "entered_at": "2025-01-01T10:00:00+00:00",
        "status": "accepted",
        "color": "mocked-color",
        "livekit": {"token": "test-token"},
    }

    assert not cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not LobbyService()._index_members(room.id)


@freeze_time("2025-01-01 10:00:00")
def test_request_entry_waiting_participant_public_room(settings):
    """While waiting, entry request to public rooms should get accepted."""
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    client = APIClient()

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    # Add a waiting participant to the room's lobby cache
    cache.set(
        f"mocked-cache-prefix_{room.id}_2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
        {
            "id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
            "username": "user1",
            "status": "waiting",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )

    LobbyService()._index_add(room.id, "2f7f162f-e7d1-421b-90e7-02bfbfbf8def")

    # Simulate a returning participant echoing its identifier
    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch.object(
            utils, "generate_livekit_config", return_value={"token": "test-token"}
        ),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {
                "username": "user1",
                "participant_id": _lobby_signer().sign(
                    "2f7f162f-e7d1-421b-90e7-02bfbfbf8def"
                ),
            },
        )

    assert response.status_code == 200

    # Verify response content matches expected structure and values
    assert response.json() == {
        "id": _lobby_signer().sign("2f7f162f-e7d1-421b-90e7-02bfbfbf8def"),
        "username": "user1",
        "status": "accepted",
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
        "livekit": {"token": "test-token"},
    }

    assert not cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not LobbyService()._index_members(room.id)


def test_request_entry_public_room_placed_cluster(
    two_livekit_clusters, fake_livekit_room_creation
):
    """Entry granted at once should come with credentials for the LiveKit cluster
    the LiveKit room is placed on, where it is created: its URL, and a token it
    signed."""
    _paris, lyon = two_livekit_clusters
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)

    with mock.patch("core.livekit.strategies.SystemRandom.random", return_value=0.75):
        response = APIClient(REMOTE_ADDR=random_remote_addr()).post(
            f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "Guest"}
        )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert Placement.objects.get(room=room).cluster == "lyon"
    fake_livekit_room_creation.assert_called_once_with(
        str(room.id), cluster=lyon, encryption_mode="none"
    )

    config = response.json()["livekit"]
    assert config["url"] == lyon.url
    assert config["room_sid"] == CREATED_LIVEKIT_ROOM_SID

    claims = jwt.decode(config["token"], lyon.api_secret, algorithms=["HS256"])
    assert claims["iss"] == lyon.api_key
    assert claims["video"]["room"] == str(room.id)


@pytest.mark.parametrize(
    ("payload", "room_sid"),
    [({}, CREATED_LIVEKIT_ROOM_SID), (LAZY_JOIN, "RM_live")],
    ids=["ensured", "known-live"],
)
def test_request_entry_accepted_participant_placed_cluster(
    payload, room_sid, two_livekit_clusters, fake_livekit_room_creation
):
    """A participant admitted from the lobby should be handed out credentials for
    the LiveKit cluster the LiveKit room is placed on, where it is created, unless
    known to be live and not asked to be ensured: its URL, and a token it signed."""
    _paris, lyon = two_livekit_clusters
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    Placement.objects.create(
        room_name=str(room.id), room=room, cluster="lyon", sid="RM_live"
    )
    client = APIClient(REMOTE_ADDR=random_remote_addr())

    with mock.patch.object(utils, "notify_participants", return_value=None):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "Guest"}
        )
    assert response.json()["livekit"] is None
    fake_livekit_room_creation.assert_not_called()
    participant_id = response.json()["id"]
    LobbyService().handle_participant_entry(
        room.id, _lobby_signer().unsign(participant_id), True
    )

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "Guest", "participant_id": participant_id, **payload},
    )
    if room_sid == "RM_live":
        fake_livekit_room_creation.assert_not_called()
    else:
        fake_livekit_room_creation.assert_called_once_with(
            str(room.id), cluster=lyon, encryption_mode="none"
        )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"

    config = response.json()["livekit"]
    assert config["url"] == lyon.url
    assert config["room_sid"] == room_sid

    claims = jwt.decode(config["token"], lyon.api_secret, algorithms=["HS256"])
    assert claims["iss"] == lyon.api_key
    assert claims["video"]["room"] == str(room.id)


@pytest.mark.parametrize("access_level", ["public", "restricted"])
@pytest.mark.parametrize(
    ("payload", "refusal"),
    [
        ({}, (503, "This room cannot be joined for now, please try again.")),
        (reporting("deleted"), (409, "This meeting has ended.")),
    ],
    ids=["unavailable", "ended"],
)
def test_request_entry_refused_keeps_the_entry(
    payload, refusal, access_level, settings, fake_livekit_room_creation
):
    """Entry granted to a room whose LiveKit room cannot be created, or whose
    meeting ended, should be answered with a 503 or a 409, leaving the participant
    where they were in the lobby."""
    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"
    room = RoomFactory(access_level=access_level)
    participant_id = str(uuid.uuid4())
    status = "waiting" if access_level == "public" else "accepted"
    cache.set(
        f"mocked-cache-prefix_{room.id}_{participant_id}",
        {
            "id": participant_id,
            "username": "Guest",
            "status": status,
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )
    fake_livekit_room_creation.side_effect = LiveKitRoomCreationError("Timed out")

    response = APIClient(REMOTE_ADDR=random_remote_addr()).post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {
            "username": "Guest",
            "participant_id": _lobby_signer().sign(participant_id),
            **payload,
        },
    )

    status_code, detail = refusal
    assert response.status_code == status_code
    assert response.json() == {"detail": detail}
    assert (
        cache.get(f"mocked-cache-prefix_{room.id}_{participant_id}")["status"] == status
    )
    assert not Placement.objects.exists()


@pytest.mark.parametrize(
    "data",
    [{}, {"username": "Guest", "failure": "deleted"}],
    ids=["without-username", "failure-without-sid"],
)
def test_request_entry_invalid_data(data):
    """Should return 400 for invalid request data."""
    room = RoomFactory()
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        data,
    )

    assert response.status_code == 400


def test_request_entry_username_too_long():
    """Should return 400 for a username exceeding 255 characters."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    with mock.patch.object(utils, "notify_participants") as mock_notify:
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "a" * 256},
        )

    assert response.status_code == 400
    assert response.json() == {
        "username": ["Ensure this field has no more than 255 characters."]
    }
    mock_notify.assert_not_called()
    assert not LobbyService()._index_members(room.id)


def test_request_entry_username_at_max_length():
    """Should accept a username of exactly 255 characters."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    with mock.patch.object(utils, "notify_participants", return_value=None):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "a" * 255},
        )

    assert response.status_code == 200
    assert response.json()["username"] == "a" * 255


def test_request_entry_room_not_found():
    """Should return 404 for non-existent room."""
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{uuid.uuid4()!s}/request-entry/",
        {"username": "anonymous"},
    )

    assert response.status_code == 404


# Tests for allow_participant_to_enter endpoint


def test_allow_participant_to_enter_anonymous():
    """Anonymous users should not be allowed to manage entry requests."""
    room = RoomFactory()
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/enter/",
        {"participant_id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def", "allow_entry": True},
    )

    assert response.status_code == 401


def test_allow_participant_to_enter_non_owner():
    """Non-privileged users should not be allowed to manage entry requests."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/enter/",
        {"participant_id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def", "allow_entry": True},
    )

    assert response.status_code == 403


def test_allow_participant_to_enter_public_room():
    """Should return 404 for public rooms that don't use the lobby system."""
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/enter/",
        {"participant_id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def", "allow_entry": True},
    )

    assert response.status_code == 404
    assert response.json() == {"message": "Room has no lobby system."}


@pytest.mark.parametrize(
    "allow_entry, updated_status", [(True, "accepted"), (False, "denied")]
)
def test_allow_participant_to_enter_success(settings, allow_entry, updated_status):
    """Should successfully update participant status when everything is correct."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    cache.set(
        f"mocked-cache-prefix_{room.id!s}_2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
        {
            "id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
            "status": "waiting",
            "username": "foo",
            "color": "123",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/enter/",
        {
            "participant_id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
            "allow_entry": allow_entry,
        },
    )

    assert response.status_code == 200
    assert response.json() == {"message": "Participant was updated."}

    participant_data = cache.get(
        f"mocked-cache-prefix_{room.id!s}_2f7f162f-e7d1-421b-90e7-02bfbfbf8def"
    )
    assert participant_data.get("status") == updated_status


def test_allow_participant_to_enter_participant_not_found(settings):
    """Should handle case when participant is not found."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    participant_data = cache.get(
        f"mocked-cache-prefix_{room.id!s}_2f7f162f-e7d1-421b-90e7-02bfbfbf8def"
    )
    assert participant_data is None

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/enter/",
        {"participant_id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def", "allow_entry": True},
    )

    assert response.status_code == 404
    assert response.json() == {"message": "Participant not found."}


def test_allow_participant_to_enter_invalid_data():
    """Should return 400 for invalid request data."""
    room = RoomFactory()
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/enter/",
        {},  # Missing required fields
    )

    assert response.status_code == 400


# Tests for list_waiting_participants endpoint


def test_list_waiting_participants_anonymous():
    """Anonymous users should not be allowed to list waiting participants."""
    room = RoomFactory()
    client = APIClient()

    response = client.get(f"/api/v1.0/rooms/{room.id}/waiting-participants/")

    assert response.status_code == 401


def test_list_waiting_participants_non_owner():
    """Non-privileged users should not be allowed to list waiting participants."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/rooms/{room.id}/waiting-participants/")

    assert response.status_code == 403


def test_list_waiting_participants_public_room():
    """Should return empty list for public rooms."""
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    # Lobby cache should be empty before the request
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not lobby_keys

    with mock.patch(
        "core.api.viewsets.LobbyService", autospec=True
    ) as mocked_lobby_service:
        response = client.get(f"/api/v1.0/rooms/{room.id}/waiting-participants/")

    # Verify lobby service was not instantiated
    mocked_lobby_service.assert_not_called()

    assert response.status_code == 200
    assert response.json() == {"participants": []}


def test_list_waiting_participants_success(settings):
    """Should successfully return list of waiting participants."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    # Add participants in the lobby
    cache.set(
        f"mocked-cache-prefix_{room.id}_2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
        {
            "id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
            "username": "user1",
            "status": "waiting",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )
    cache.set(
        f"mocked-cache-prefix_{room.id}_f4ca3ab8a6c04ad88097b8da33f60f10",
        {
            "id": "f4ca3ab8a6c04ad88097b8da33f60f10",
            "username": "user2",
            "status": "waiting",
            "color": "#654321",
            "entered_at": "2025-01-01T10:05:00+00:00",
        },
    )
    lobby_service = LobbyService()
    lobby_service._index_add(room.id, "2f7f162f-e7d1-421b-90e7-02bfbfbf8def")
    lobby_service._index_add(room.id, "f4ca3ab8a6c04ad88097b8da33f60f10")

    response = client.get(f"/api/v1.0/rooms/{room.id}/waiting-participants/")

    assert response.status_code == 200

    assert response.json() == {
        "participants": [
            {
                "id": "f4ca3ab8a6c04ad88097b8da33f60f10",
                "username": "user2",
                "status": "waiting",
                "color": "#654321",
                "entered_at": "2025-01-01T10:05:00+00:00",
            },
            {
                "id": "2f7f162f-e7d1-421b-90e7-02bfbfbf8def",
                "username": "user1",
                "status": "waiting",
                "color": "#123456",
                "entered_at": "2025-01-01T10:00:00+00:00",
            },
        ]
    }


def test_list_waiting_participants_empty(settings):
    """Should handle case when there are no waiting participants."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    # Lobby cache should be empty before the request
    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert not lobby_keys

    response = client.get(f"/api/v1.0/rooms/{room.id}/waiting-participants/")

    assert response.status_code == 200
    assert response.json() == {"participants": []}


@mock.patch.object(utils, "notify_participants", return_value=None)
@mock.patch.object(
    utils, "generate_livekit_config", return_value={"token": "test-token"}
)
def test_request_entry_throttling_anonymous_unidentified(
    mock_notify_participants, mock_generate_livekit_config, settings
):
    """Requests without a participant identifier should not be throttled."""

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["request_entry"] = "1/minute"

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user"},
    )

    assert response.status_code == 200

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user"},
    )

    assert response.status_code == 200


@mock.patch.object(utils, "notify_participants", return_value=None)
@mock.patch.object(
    utils, "generate_livekit_config", return_value={"token": "test-token"}
)
def test_request_entry_throttling_anonymous_identified(
    mock_notify_participants, mock_generate_livekit_config, settings
):
    """Identified requests should be throttled after exceeding the rate limit."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["request_entry"] = "2/minute"

    participant_id = _lobby_signer().sign(str(uuid.uuid4()))

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user", "participant_id": participant_id},
    )
    assert response.status_code == 200

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user", "participant_id": participant_id},
    )
    assert response.status_code == 200

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user", "participant_id": participant_id},
    )

    assert response.status_code == 429


@mock.patch.object(utils, "notify_participants", return_value=None)
@mock.patch.object(
    utils, "generate_livekit_config", return_value={"token": "test-token"}
)
def test_request_entry_throttling_authenticated_user(
    mock_notify_participants, mock_generate_livekit_config, settings
):
    """Authenticated users should be throttled."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    client = APIClient()
    client.force_login(user)

    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["request_entry"] = "2/minute"

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user"},
    )
    assert response.status_code == 200

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user"},
    )
    assert response.status_code == 200

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user"},
    )

    assert response.status_code == 429


@pytest.mark.parametrize(
    "payload", [{}, reporting("deleted")], ids=["default", "deleted"]
)
def test_request_entry_with_participant_id(payload, settings):
    """Echoing the issued identifier keeps the lobby identity, whatever is reported."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user", **payload},
        )

        assert response.status_code == 200
        participant_id = response.json()["id"]

        # Echoing the identifier must be recognized as the same
        # participant: no duplicate in the lobby
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user", "participant_id": participant_id, **payload},
        )

    assert response.status_code == 200
    assert response.json()["id"] == participant_id
    assert response.json()["status"] == "waiting"

    lobby_keys = cache.keys(f"mocked-cache-prefix_{room.id}_*")
    assert len(lobby_keys) == 1


def test_request_entry_unknown_participant_id_not_seeded(settings):
    """A valid signed credential with no cached record creates a new participant."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    forged_id = str(uuid.uuid4())

    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {
                "username": "test_user",
                "participant_id": _lobby_signer().sign(forged_id),
            },
        )

    assert response.status_code == 200
    assert _lobby_signer().unsign(response.json()["id"]) != forged_id

    # Nothing was stored under the forged identifier
    assert cache.get(f"mocked-cache-prefix_{room.id}_{forged_id}") is None


def test_request_entry_participant_id_bound_to_room(settings):
    """An identifier minted for one room must not be honored in another."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    other_room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user"},
        )
        participant_id = response.json()["id"]

        response = client.post(
            f"/api/v1.0/rooms/{other_room.id}/request-entry/",
            {"username": "test_user", "participant_id": participant_id},
        )

    assert response.status_code == 200
    assert response.json()["id"] != participant_id


def test_request_entry_legacy_cookie_ignored():
    """The retired cookie channel must not be honored anymore."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    legacy_participant_id = str(uuid.uuid4())
    client.cookies["lobbyParticipantId"] = legacy_participant_id

    with (
        mock.patch.object(utils, "notify_participants", return_value=None),
        mock.patch.object(utils, "generate_color", return_value="mocked-color"),
    ):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/",
            {"username": "test_user"},
        )

    assert response.status_code == 200
    returned_id = response.json()["id"]
    assert returned_id != legacy_participant_id
    uuid.UUID(_lobby_signer().unsign(returned_id))


def test_request_entry_malformed_participant_id(settings):
    """A malformed polling credential is rejected with a 400."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user", "participant_id": "../../../evil-key"},
    )

    assert response.status_code == 400
    assert "participant_id" in response.json()


@mock.patch.object(utils, "notify_participants", return_value=None)
@mock.patch.object(utils, "generate_livekit_config")
def test_request_entry_rejects_unsigned_id(generate_config, _notify):
    """Knowing the public UUID must not grant admission."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "Guest"}
    )
    assert response.status_code == 200
    public_id = _lobby_signer().unsign(response.json()["id"])
    LobbyService().handle_participant_entry(room.id, public_id, True)

    response = APIClient().post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "Impersonator", "participant_id": public_id},
    )

    assert response.status_code == 400
    assert "participant_id" in response.json()
    generate_config.assert_not_called()


@mock.patch.object(utils, "notify_participants", return_value=None)
@mock.patch.object(utils, "generate_livekit_config")
def test_request_entry_rejects_tampered_credential(generate_config, _notify):
    """Modifying a signed credential must invalidate it."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "Guest"}
    )
    assert response.status_code == 200
    credential = response.json()["id"]
    public_id = _lobby_signer().unsign(credential)
    LobbyService().handle_participant_entry(room.id, public_id, True)

    response = APIClient().post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "Impersonator", "participant_id": credential + "x"},
    )

    assert response.status_code == 400
    assert "participant_id" in response.json()
    generate_config.assert_not_called()


@mock.patch.object(utils, "notify_participants", return_value=None)
@mock.patch.object(utils, "generate_livekit_config")
def test_request_entry_rejects_wrong_signing_secret(generate_config, _notify):
    """A credential signed with another secret must not grant admission."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "Guest"}
    )
    assert response.status_code == 200
    public_id = _lobby_signer().unsign(response.json()["id"])
    LobbyService().handle_participant_entry(room.id, public_id, True)

    forged = signing.Signer(
        key="incorrect-test-signing-secret",
        salt="core.lobby.participant",
        fallback_keys=[],
    ).sign(public_id)

    response = APIClient().post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "Impersonator", "participant_id": forged},
    )

    assert response.status_code == 400
    assert "participant_id" in response.json()
    generate_config.assert_not_called()


@mock.patch.object(utils, "notify_participants", return_value=None)
@mock.patch.object(
    utils, "generate_livekit_config", return_value={"token": "test-token"}
)
def test_request_entry_accepts_signed_credential(generate_config, _notify):
    """The signed credential grants admission using the public LiveKit UUID."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "Guest"}
    )
    assert response.status_code == 200
    credential = response.json()["id"]
    public_id = _lobby_signer().unsign(credential)
    assert credential != public_id
    LobbyService().handle_participant_entry(room.id, public_id, True)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "Guest", "participant_id": credential},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["id"] == credential
    assert response.json()["livekit"] == {"token": "test-token"}
    generate_config.assert_called_once()
    assert generate_config.call_args.kwargs["participant_id"] == public_id


@mock.patch(
    "core.services.participants_management.ParticipantsManagement.check_if_in_meeting",
    return_value=True,
)
def test_lobby_not_affected_by_recording_setting(mock_check, settings):
    """The recording opt-out must not leak into the lobby capability."""
    settings.RECORDING_AUTHENTICATED_PARTICIPANTS_ENABLED = False
    room = RoomFactory(access_level=RoomAccessLevel.TRUSTED)
    user = UserFactory()
    client = APIClient()
    client.force_login(user)
    response = client.get(f"/api/v1.0/rooms/{room.id}/waiting-participants/")

    assert response.status_code == 200


# Tests for the lobby of encrypted rooms


def _advertised_encryption_mode(livekit):
    """Return the encryption mode a LiveKit token sets on the room it creates."""
    claims = jwt.decode(
        livekit["token"],
        settings.LIVEKIT_CONFIGURATION["api_secret"],
        algorithms=["HS256"],
    )
    return json.loads(claims["roomConfig"]["metadata"])["encryption_mode"]


@pytest.mark.parametrize(
    ("access_level", "authenticated", "expected_status"),
    [
        (RoomAccessLevel.PUBLIC, False, "accepted"),
        (RoomAccessLevel.PUBLIC, True, "accepted"),
        (RoomAccessLevel.TRUSTED, False, "waiting"),
        (RoomAccessLevel.TRUSTED, True, "accepted"),
        (RoomAccessLevel.RESTRICTED, False, "waiting"),
        (RoomAccessLevel.RESTRICTED, True, "waiting"),
    ],
)
@mock.patch.object(utils, "notify_participants", return_value=None)
def test_request_entry_encrypted_room_follows_access_level(
    mock_notify_participants, access_level, authenticated, expected_status
):
    """
    Encryption should not change who goes through the lobby: it only depends
    on the access level, as in any other room.
    """
    room = RoomFactory(access_level=access_level, encryption_mode="basic")
    client = APIClient()
    if authenticated:
        client.force_login(UserFactory())

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "test_user"}
    )

    assert response.status_code == 200
    assert response.json()["status"] == expected_status
    if expected_status == "accepted":
        assert _advertised_encryption_mode(response.json()["livekit"]) == "basic"
    else:
        assert response.json()["livekit"] is None


@pytest.mark.parametrize("encryption_mode", ["none", "basic"])
@mock.patch.object(utils, "notify_participants", return_value=None)
def test_request_entry_accepted_gets_encryption_mode(
    mock_notify_participants, encryption_mode
):
    """A participant let in from the lobby should get a token advertising the
    room's encryption mode."""
    room = RoomFactory(
        access_level=RoomAccessLevel.RESTRICTED, encryption_mode=encryption_mode
    )
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "test_user"}
    )

    assert response.json()["status"] == "waiting"
    credential = response.json()["id"]
    LobbyService().handle_participant_entry(
        room.id, _lobby_signer().unsign(credential), True
    )

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user", "participant_id": credential},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert _advertised_encryption_mode(response.json()["livekit"]) == encryption_mode


@mock.patch.object(utils, "notify_participants", return_value=None)
def test_request_entry_accepted_gets_current_encryption_mode(mock_notify_participants):
    """A participant let in should get the encryption mode the room has by then,
    not the one it had when they started waiting."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "test_user"}
    )

    assert response.json()["status"] == "waiting"
    credential = response.json()["id"]

    room.encryption_mode = "basic"
    room.save()
    LobbyService().handle_participant_entry(
        room.id, _lobby_signer().unsign(credential), True
    )

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/request-entry/",
        {"username": "test_user", "participant_id": credential},
    )

    assert response.json()["status"] == "accepted"
    assert _advertised_encryption_mode(response.json()["livekit"]) == "basic"
