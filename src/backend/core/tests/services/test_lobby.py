"""
Test lobby service.
"""

# pylint: disable=W0621,W0613, W0212, R0913, C0302, R0917
# ruff: noqa: PLR0913, PLR0917

import uuid
from unittest import mock

from django.conf import settings as django_settings
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache

import pytest
from freezegun import freeze_time

from core import utils
from core.factories import RoomFactory, UserFactory, UserResourceAccessFactory
from core.models import RoleChoices, RoomAccessLevel
from core.services.lobby import (
    LobbyParticipant,
    LobbyParticipantNotFound,
    LobbyParticipantParsingError,
    LobbyParticipantStatus,
    LobbyService,
)
from core.utils import NotificationError

pytestmark = pytest.mark.django_db


@pytest.fixture
def lobby_service():
    """Return a LobbyService instance."""
    return LobbyService()


@pytest.fixture
def participant_id():
    """Return a string ID for test participant."""
    return "test-participant-id"


@pytest.fixture
def username():
    """Return a username for test participant."""
    return "test-username"


@pytest.fixture
def participant_dict():
    """Return a valid participant dictionary."""
    return {
        "status": "waiting",
        "username": "test-username",
        "id": "test-participant-id",
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }


@pytest.fixture
def participant_data():
    """Return a valid LobbyParticipant instance."""
    return LobbyParticipant(
        status=LobbyParticipantStatus.WAITING,
        username="test-username",
        id="test-participant-id",
        color="#123456",
        entered_at="2025-01-01T10:00:00+00:00",
    )


def test_lobby_participant_to_dict(participant_data):
    """Test LobbyParticipant serialization to dict."""
    result = participant_data.to_dict()

    assert result["status"] == "waiting"
    assert result["username"] == "test-username"
    assert result["id"] == "test-participant-id"
    assert result["color"] == "#123456"
    assert result["entered_at"] == "2025-01-01T10:00:00+00:00"


def test_lobby_participant_from_dict_success(participant_dict):
    """Test successful LobbyParticipant creation from dict."""
    participant = LobbyParticipant.from_dict(participant_dict)

    assert participant.status == LobbyParticipantStatus.WAITING
    assert participant.username == "test-username"
    assert participant.id == "test-participant-id"
    assert participant.color == "#123456"
    assert participant.entered_at == "2025-01-01T10:00:00+00:00"


def test_lobby_participant_from_dict_missing_entered_at():
    """`entered_at` is mandatory; data without it is rejected."""
    data = {
        "status": "waiting",
        "username": "test-username",
        "id": "test-participant-id",
        "color": "#123456",
    }

    with pytest.raises(LobbyParticipantParsingError, match="Invalid participant data"):
        LobbyParticipant.from_dict(data)


def test_lobby_participant_from_dict_default_status():
    """Test LobbyParticipant creation with missing status defaults to UNKNOWN."""
    data_without_status = {
        "username": "test-username",
        "id": "test-participant-id",
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }

    participant = LobbyParticipant.from_dict(data_without_status)

    assert participant.status == LobbyParticipantStatus.UNKNOWN
    assert participant.username == "test-username"
    assert participant.id == "test-participant-id"
    assert participant.color == "#123456"


def test_lobby_participant_from_dict_missing_fields():
    """Test LobbyParticipant creation with missing fields."""
    invalid_data = {"username": "test-username"}

    with pytest.raises(LobbyParticipantParsingError, match="Invalid participant data"):
        LobbyParticipant.from_dict(invalid_data)


def test_lobby_participant_from_dict_invalid_status():
    """Test LobbyParticipant creation with invalid status."""
    invalid_data = {
        "status": "invalid_status",
        "username": "test-username",
        "id": "test-participant-id",
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }

    with pytest.raises(LobbyParticipantParsingError, match="Invalid participant data"):
        LobbyParticipant.from_dict(invalid_data)


def test_lobby_participant_livekit_identity_is_cached_but_not_public():
    """The LiveKit identity (a user's `sub`) is cached but never exposed."""
    participant = LobbyParticipant(
        status=LobbyParticipantStatus.WAITING,
        username="test-username",
        id="test-participant-id",
        color="#123456",
        entered_at="2025-01-01T10:00:00+00:00",
        livekit_identity="user-sub",
    )

    assert "livekit_identity" not in participant.to_dict()
    assert participant.to_cache_dict()["livekit_identity"] == "user-sub"
    assert LobbyParticipant.from_dict(participant.to_cache_dict()) == participant


def test_lobby_participant_from_dict_without_livekit_identity(participant_dict):
    """Entries cached before `livekit_identity` existed default to the participant id."""
    participant = LobbyParticipant.from_dict(participant_dict)

    assert participant.livekit_identity == "test-participant-id"


def test_get_cache_key(lobby_service, participant_id):
    """Test cache key generation."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    cache_key = lobby_service._get_cache_key(room.id, participant_id)

    expected_key = f"{django_settings.LOBBY_KEY_PREFIX}_{room.id!s}_{participant_id}"
    assert cache_key == expected_key


def test_can_bypass_lobby_public_room(lobby_service):
    """Should return True for public rooms regardless of user auth and role."""
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)

    # Anonymous user
    user = mock.Mock()
    user.is_authenticated = False
    assert lobby_service.can_bypass_lobby(room, user, role=None) is True

    # Authenticated user
    user.is_authenticated = True
    assert lobby_service.can_bypass_lobby(room, user, role=None) is True


def test_can_bypass_lobby_trusted_room_authenticated(lobby_service):
    """Should return True for trusted rooms with authenticated users."""
    room = RoomFactory(access_level=RoomAccessLevel.TRUSTED)

    # Authenticated user
    user = mock.Mock()
    user.is_authenticated = True
    assert lobby_service.can_bypass_lobby(room, user, role=None) is True


def test_can_bypass_lobby_trusted_room_anonymous(lobby_service):
    """Should return False for trusted rooms with anonymous users."""
    room = RoomFactory(access_level=RoomAccessLevel.TRUSTED)

    # Anonymous user
    user = mock.Mock()
    user.is_authenticated = False
    assert lobby_service.can_bypass_lobby(room, user, role=None) is False


def test_can_bypass_lobby_private_room(lobby_service):
    """Should return False for private rooms regardless of user auth if role is not."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)

    # Anonymous user
    user = mock.Mock()
    user.is_authenticated = False
    assert lobby_service.can_bypass_lobby(room, user, role=None) is False

    # Authenticated user
    user.is_authenticated = True
    assert lobby_service.can_bypass_lobby(room, user, role=None) is False


@pytest.mark.parametrize(
    "role",
    [RoleChoices.MEMBER, RoleChoices.ADMIN, RoleChoices.OWNER],
)
def test_can_bypass_lobby_private_room_with_any_role(role, lobby_service):
    """Should return True for private rooms if the user is authenticated and has any role."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)

    user = mock.Mock()
    user.is_authenticated = True
    assert lobby_service.can_bypass_lobby(room, user, role=role) is True


@mock.patch("core.utils.generate_livekit_config")
def test_request_entry_public_room(
    mock_generate_config, lobby_service, participant_id, username, settings
):
    """Test requesting entry to a public room."""
    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    user = AnonymousUser()

    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)

    cache.set(
        f"mocked-cache-prefix_{room.id}_{participant_id}",
        {
            "id": participant_id,
            "username": username,
            "status": "waiting",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )

    mock_generate_config.return_value = {"token": "test-token"}

    participant, livekit_config = lobby_service.request_entry(
        room, user, username, participant_id=participant_id
    )

    assert participant.status == LobbyParticipantStatus.ACCEPTED
    assert livekit_config == {"token": "test-token"}
    mock_generate_config.assert_called_once_with(
        room_id=str(room.id),
        user=user,
        username=username,
        color=participant.color,
        configuration=room.configuration,
        participant_id=participant_id,
        role=None,
        encryption_mode="none",
    )


@mock.patch("core.utils.generate_livekit_config")
def test_request_entry_trusted_room(
    mock_generate_config, lobby_service, participant_id, username, settings
):
    """Test requesting entry to a trusted room when the user is authenticated."""
    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    user = UserFactory()

    room = RoomFactory(access_level=RoomAccessLevel.TRUSTED)

    cache.set(
        f"mocked-cache-prefix_{room.id}_{participant_id}",
        {
            "id": participant_id,
            "username": username,
            "status": "waiting",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
            "livekit_identity": str(user.sub),
        },
    )

    mock_generate_config.return_value = {"token": "test-token"}

    participant, livekit_config = lobby_service.request_entry(
        room, user, username, participant_id=participant_id
    )

    assert participant.status == LobbyParticipantStatus.ACCEPTED
    assert livekit_config == {"token": "test-token"}
    mock_generate_config.assert_called_once_with(
        room_id=str(room.id),
        user=user,
        username=username,
        color=participant.color,
        configuration=room.configuration,
        participant_id=participant_id,
        role=None,
        encryption_mode="none",
    )


@mock.patch("core.services.lobby.LobbyService._notify_entry_request")
@mock.patch("core.services.lobby.LobbyService._create_participant")
def test_request_entry_new_participant(
    mock_create, mock_notify, lobby_service, participant_id, username
):
    """A new participant gets a server-minted identifier - any provided
    one is unknown to the lobby and therefore discarded - and the room is
    notified of the entry request."""

    user = AnonymousUser()

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)

    lobby_service._get_participant = mock.Mock(return_value=None)

    participant_data = LobbyParticipant(
        status=LobbyParticipantStatus.WAITING,
        username=username,
        id=participant_id,
        color="#123456",
        entered_at="2025-01-01T10:00:00+00:00",
    )
    mock_create.return_value = participant_data

    forged_id = str(uuid.uuid4())
    participant, livekit_config = lobby_service.request_entry(
        room, user, username, participant_id=forged_id
    )

    assert participant == participant_data
    assert livekit_config is None
    # The provided identifier was looked up, found unknown, and replaced
    # by a freshly minted participant
    lobby_service._get_participant.assert_called_once_with(room.id, forged_id)
    mock_create.assert_called_once_with(username, user)
    mock_notify.assert_called_once_with(str(room.id))


@mock.patch("core.services.lobby.LobbyService.refresh_waiting_status")
def test_request_entry_waiting_participant(
    mock_refresh, lobby_service, participant_id, username
):
    """Test requesting entry for a waiting participant."""
    user = AnonymousUser()

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)

    mocked_participant = LobbyParticipant(
        status=LobbyParticipantStatus.WAITING,
        username=username,
        id=participant_id,
        color="#123456",
        entered_at="2025-01-01T10:00:00+00:00",
    )
    lobby_service._get_participant = mock.Mock(return_value=mocked_participant)

    participant, livekit_config = lobby_service.request_entry(
        room, user, username, participant_id=participant_id
    )

    assert participant.status == LobbyParticipantStatus.WAITING
    assert livekit_config is None
    mock_refresh.assert_called_once_with(room.id, participant_id)
    lobby_service._get_participant.assert_called_once_with(room.id, participant_id)


@mock.patch("core.utils.generate_livekit_config")
def test_request_entry_accepted_participant(
    mock_generate_config, lobby_service, participant_id, username, settings
):
    """Test requesting entry for an accepted participant."""
    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"
    user = AnonymousUser()

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)

    cache.set(
        f"mocked-cache-prefix_{room.id}_{participant_id}",
        {
            "id": participant_id,
            "username": username,
            "status": "accepted",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )

    mock_generate_config.return_value = {"token": "test-token"}

    participant, livekit_config = lobby_service.request_entry(
        room, user, username, participant_id=participant_id
    )

    assert participant.status == LobbyParticipantStatus.ACCEPTED
    assert livekit_config == {"token": "test-token"}
    mock_generate_config.assert_called_once_with(
        room_id=str(room.id),
        user=user,
        username=username,
        color="#123456",
        configuration=room.configuration,
        participant_id="test-participant-id",
        role=None,
        encryption_mode="none",
    )


@mock.patch("core.utils.generate_livekit_config")
def test_request_entry_accepted_participant_username_is_bound(
    mock_generate_config, lobby_service, participant_id, settings
):
    """An accepted identifier must join under the username the host accepted.

    The participant identifier is a bearer value: a stolen or replayed
    identifier must not be able to enter the room under a different
    display name than the one the acceptance decision was made on.
    """
    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"
    user = AnonymousUser()

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)

    lobby_service._save_participant(
        room.id,
        LobbyParticipant(
            id=participant_id,
            username="accepted-name",
            status=LobbyParticipantStatus.ACCEPTED,
            color="#123456",
            entered_at="2025-01-01T10:00:00+00:00",
        ),
    )

    mock_generate_config.return_value = {"token": "test-token"}

    participant, livekit_config = lobby_service.request_entry(
        room, user, "spoofed-name", participant_id=participant_id
    )

    assert participant.status == LobbyParticipantStatus.ACCEPTED
    assert livekit_config == {"token": "test-token"}
    assert mock_generate_config.call_args.kwargs["username"] == "accepted-name"


@mock.patch("core.utils.generate_livekit_config")
def test_request_entry_participant_with_role(
    mock_generate_config, lobby_service, participant_id, username, settings
):
    """Test requesting entry for a participant with a role on the room."""
    settings.LOBBY_KEY_PREFIX = "mocked-cache-prefix"

    user = UserFactory()

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)

    UserResourceAccessFactory(resource=room, user=user, role="administrator")

    cache.set(
        f"mocked-cache-prefix_{room.id}_{participant_id}",
        {
            "id": participant_id,
            "username": username,
            "status": "accepted",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
            "livekit_identity": str(user.sub),
        },
    )

    mock_generate_config.return_value = {"token": "test-token"}

    participant, livekit_config = lobby_service.request_entry(
        room, user, username, participant_id=participant_id
    )

    assert participant.status == LobbyParticipantStatus.ACCEPTED
    assert livekit_config == {"token": "test-token"}
    mock_generate_config.assert_called_once_with(
        room_id=str(room.id),
        user=user,
        username=username,
        color="#123456",
        configuration=room.configuration,
        participant_id="test-participant-id",
        role="administrator",
        encryption_mode="none",
    )


@mock.patch("core.services.lobby.cache")
def test_refresh_waiting_status(mock_cache, lobby_service, participant_id):
    """Test refreshing waiting status for a participant."""
    lobby_service._get_cache_key = mock.Mock(return_value="mocked_cache_key")
    lobby_service._index_touch = mock.Mock()
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    lobby_service.refresh_waiting_status(room.id, participant_id)
    mock_cache.touch.assert_called_once_with(
        "mocked_cache_key", django_settings.LOBBY_WAITING_TIMEOUT
    )
    lobby_service._index_touch.assert_called_once_with(room.id)


@mock.patch("core.services.lobby.cache")
@mock.patch("core.utils.generate_color")
@mock.patch("core.utils.notify_participants")
@mock.patch("core.services.lobby.LobbyService._index_add")
@freeze_time("2025-01-01 10:00:00")
def test_create_participant_not_persisted_until_saved(
    mock_index_add,
    mock_notify,
    mock_generate_color,
    mock_cache,
    lobby_service,
    username,
):
    """Creation is in-memory; explicitly saving persists and indexes the participant."""
    mock_generate_color.return_value = "#123456"
    lobby_service._get_cache_key = mock.Mock(return_value="mocked_cache_key")

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    participant = lobby_service._create_participant(username, AnonymousUser())

    # The identifier is minted server-side
    uuid.UUID(participant.id)
    mock_generate_color.assert_called_once_with(participant.id)
    assert participant.status == LobbyParticipantStatus.WAITING
    assert participant.username == username
    assert participant.color == "#123456"
    assert participant.entered_at == "2025-01-01T10:00:00+00:00"
    # Anonymous participants join LiveKit under their participant id
    assert participant.livekit_identity == participant.id

    mock_cache.set.assert_not_called()
    mock_index_add.assert_not_called()
    lobby_service._save_participant(room.id, participant)

    lobby_service._get_cache_key.assert_called_once_with(room.id, participant.id)

    mock_cache.set.assert_called_once_with(
        "mocked_cache_key",
        participant.to_cache_dict(),
        timeout=django_settings.LOBBY_WAITING_TIMEOUT,
    )
    mock_index_add.assert_called_once_with(room.id, participant.id)


@mock.patch("core.utils.notify_participants")
@mock.patch("core.services.lobby.LobbyService._index_add")
def test_enter_with_notification_error(
    mock_index_add,
    mock_notify,
    lobby_service,
    participant_id,
    username,
):
    """A notification error must not break the entry request flow."""
    mock_notify.side_effect = NotificationError("Error notifying")

    lobby_service._notify_entry_request("room-id")

    mock_notify.assert_called_once_with(
        room_name="room-id", notification_data={"type": "participantWaiting"}
    )


@mock.patch("core.services.lobby.cache")
def test_get_participant_not_found(mock_cache, lobby_service, participant_id):
    """Test getting a participant that doesn't exist."""
    mock_cache.get.return_value = None
    lobby_service._get_cache_key = mock.Mock(return_value="mocked_cache_key")

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    result = lobby_service._get_participant(room.id, participant_id)

    assert result is None

    lobby_service._get_cache_key.assert_called_once_with(room.id, participant_id)
    mock_cache.get.assert_called_once_with("mocked_cache_key")


@mock.patch("core.services.lobby.cache")
@mock.patch("core.services.lobby.LobbyParticipant.from_dict")
def test_get_participant_parsing_error(
    mock_from_dict, mock_cache, lobby_service, participant_id
):
    """Test handling corrupted participant data."""
    mock_cache.get.return_value = {"some": "data"}
    lobby_service._get_cache_key = mock.Mock(return_value="mocked_cache_key")
    mock_from_dict.side_effect = LobbyParticipantParsingError("Invalid data")

    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    result = lobby_service._get_participant(room.id, participant_id)

    assert result is None
    lobby_service._get_cache_key.assert_called_once_with(room.id, participant_id)
    mock_cache.delete.assert_called_once_with("mocked_cache_key")


@mock.patch("core.services.lobby.cache")
def test_list_waiting_participants_empty(mock_cache, lobby_service):
    """Test listing waiting participants when none exist."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    lobby_service._index_members = mock.Mock(return_value=[])
    lobby_service._index_remove = mock.Mock()

    result = lobby_service.list_waiting_participants(room.id)

    assert result == ()
    lobby_service._index_members.assert_called_once_with(room.id)
    lobby_service._index_remove.assert_not_called()
    mock_cache.get_many.assert_not_called()


@mock.patch("core.services.lobby.cache")
def test_list_waiting_participants(
    mock_cache, lobby_service, participant_dict, settings
):
    """Test listing waiting participants with valid data."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    cache_key = f"{settings.LOBBY_KEY_PREFIX}_{room.id!s}_participant1"
    lobby_service._index_members = mock.Mock(return_value=["participant1"])
    lobby_service._index_remove = mock.Mock()
    mock_cache.get_many.return_value = {cache_key: participant_dict}

    result = lobby_service.list_waiting_participants(room.id)

    assert len(result) == 1
    assert result[0]["status"] == "waiting"
    assert result[0]["username"] == "test-username"
    lobby_service._index_members.assert_called_once_with(room.id)
    lobby_service._index_remove.assert_called_once_with(room.id)
    mock_cache.get_many.assert_called_once_with([cache_key])


@mock.patch("core.services.lobby.cache")
def test_list_waiting_participants_multiple(mock_cache, lobby_service):
    """Test listing multiple waiting participants with valid data."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    cache_key1 = f"{django_settings.LOBBY_KEY_PREFIX}_{room.id!s}_participant1"
    cache_key2 = f"{django_settings.LOBBY_KEY_PREFIX}_{room.id!s}_participant2"

    participant1 = {
        "status": "waiting",
        "username": "user1",
        "id": "participant1",
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }

    participant2 = {
        "status": "waiting",
        "username": "user2",
        "id": "participant2",
        "color": "#654321",
        "entered_at": "2025-01-01T10:05:00+00:00",
    }

    lobby_service._index_members = mock.Mock(
        return_value=["participant1", "participant2"]
    )
    lobby_service._index_remove = mock.Mock()
    mock_cache.get_many.return_value = {
        cache_key1: participant1,
        cache_key2: participant2,
    }

    result = lobby_service.list_waiting_participants(room.id)

    assert len(result) == 2

    # Most recent entry comes first
    assert [p["id"] for p in result] == ["participant2", "participant1"]
    assert result[0]["username"] == "user2"
    assert result[1]["username"] == "user1"

    # Verify all participants have waiting status
    assert all(p["status"] == "waiting" for p in result)

    lobby_service._index_members.assert_called_once_with(room.id)
    mock_cache.get_many.assert_called_once_with([cache_key1, cache_key2])


@mock.patch("core.services.lobby.cache")
def test_list_waiting_participants_corrupted_data(mock_cache, lobby_service, settings):
    """Test listing waiting participants with corrupted data."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    cache_key = f"{settings.LOBBY_KEY_PREFIX}_{room.id!s}_participant1"
    lobby_service._index_members = mock.Mock(return_value=["participant1"])
    lobby_service._index_remove = mock.Mock()
    mock_cache.get_many.return_value = {cache_key: {"invalid": "data"}}

    result = lobby_service.list_waiting_participants(room.id)

    assert result == ()
    mock_cache.delete.assert_called_once_with(cache_key)


@mock.patch("core.services.lobby.cache")
def test_list_waiting_participants_partially_corrupted(mock_cache, lobby_service):
    """Test listing waiting participants with one valid and one corrupted entry."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    cache_key1 = f"{django_settings.LOBBY_KEY_PREFIX}_{room.id!s}_participant1"
    cache_key2 = f"{django_settings.LOBBY_KEY_PREFIX}_{room.id!s}_participant2"

    valid_participant = {
        "status": "waiting",
        "username": "user2",
        "id": "participant2",
        "color": "#654321",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }

    corrupted_participant = {"invalid": "data"}

    lobby_service._index_members = mock.Mock(
        return_value=["participant1", "participant2"]
    )
    lobby_service._index_remove = mock.Mock()
    mock_cache.get_many.return_value = {
        cache_key1: corrupted_participant,
        cache_key2: valid_participant,
    }

    result = lobby_service.list_waiting_participants(room.id)

    # Check that only the valid participant is returned
    assert len(result) == 1
    assert result[0]["id"] == "participant2"
    assert result[0]["status"] == "waiting"
    assert result[0]["username"] == "user2"

    # Verify corrupted entry was deleted
    mock_cache.delete.assert_called_once_with(cache_key1)

    # Verify both cache keys were queried
    mock_cache.get_many.assert_called_once_with([cache_key1, cache_key2])


@mock.patch("core.services.lobby.cache")
def test_list_waiting_participants_non_waiting(mock_cache, lobby_service):
    """Test listing only waiting participants (not accepted/denied)."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    cache_key1 = f"{django_settings.LOBBY_KEY_PREFIX}_{room.id!s}_participant1"
    cache_key2 = f"{django_settings.LOBBY_KEY_PREFIX}_{room.id!s}_participant2"

    participant1 = {
        "status": "waiting",
        "username": "user1",
        "id": "participant1",
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }
    participant2 = {
        "status": "accepted",
        "username": "user2",
        "id": "participant2",
        "color": "#654321",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }

    lobby_service._index_members = mock.Mock(
        return_value=["participant1", "participant2"]
    )
    lobby_service._index_remove = mock.Mock()
    mock_cache.get_many.return_value = {
        cache_key1: participant1,
        cache_key2: participant2,
    }

    result = lobby_service.list_waiting_participants(room.id)

    assert len(result) == 1
    assert result[0]["id"] == "participant1"
    assert result[0]["status"] == "waiting"


@mock.patch("core.services.lobby.LobbyService._update_participant_status")
def test_handle_participant_entry_allow(mock_update, lobby_service, participant_id):
    """Test handling allowed participant entry."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    lobby_service.handle_participant_entry(room.id, participant_id, allow_entry=True)

    mock_update.assert_called_once_with(
        room.id,
        participant_id,
        status=LobbyParticipantStatus.ACCEPTED,
        timeout=django_settings.LOBBY_ACCEPTED_TIMEOUT,
    )


@mock.patch("core.services.lobby.LobbyService._update_participant_status")
def test_handle_participant_entry_deny(mock_update, lobby_service, participant_id):
    """Test handling denied participant entry."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    lobby_service.handle_participant_entry(room.id, participant_id, allow_entry=False)

    mock_update.assert_called_once_with(
        room.id,
        participant_id,
        status=LobbyParticipantStatus.DENIED,
        timeout=django_settings.LOBBY_DENIED_TIMEOUT,
    )


@mock.patch("core.services.lobby.cache")
def test_update_participant_status_not_found(mock_cache, lobby_service, participant_id):
    """Test updating status for non-existent participant."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    mock_cache.get.return_value = None
    lobby_service._get_cache_key = mock.Mock(return_value="mocked_cache_key")

    with pytest.raises(LobbyParticipantNotFound, match="Participant not found"):
        lobby_service._update_participant_status(
            room.id,
            participant_id,
            status=LobbyParticipantStatus.ACCEPTED,
            timeout=60,
        )

    lobby_service._get_cache_key.assert_called_once_with(room.id, participant_id)
    mock_cache.get.assert_called_once_with("mocked_cache_key")


@mock.patch("core.services.lobby.cache")
@mock.patch("core.services.lobby.LobbyParticipant.from_dict")
def test_update_participant_status_corrupted_data(
    mock_from_dict, mock_cache, lobby_service, participant_id
):
    """Test updating status with corrupted participant data."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    mock_cache.get.return_value = {"some": "data"}
    mock_from_dict.side_effect = LobbyParticipantParsingError("Invalid data")
    lobby_service._get_cache_key = mock.Mock(return_value="mocked_cache_key")

    with pytest.raises(LobbyParticipantParsingError):
        lobby_service._update_participant_status(
            room.id,
            participant_id,
            status=LobbyParticipantStatus.ACCEPTED,
            timeout=60,
        )

    mock_cache.delete.assert_called_once_with("mocked_cache_key")
    lobby_service._get_cache_key.assert_called_once_with(room.id, participant_id)


@mock.patch("core.services.lobby.cache")
def test_update_participant_status_success(mock_cache, lobby_service, participant_id):
    """Test successful participant status update."""
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    participant_dict = {
        "status": "waiting",
        "username": "test-username",
        "id": participant_id,
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }

    mock_cache.get.return_value = participant_dict
    lobby_service._get_cache_key = mock.Mock(return_value="mocked_cache_key")
    lobby_service._index_touch = mock.Mock()

    lobby_service._update_participant_status(
        room.id,
        participant_id,
        status=LobbyParticipantStatus.ACCEPTED,
        timeout=60,
    )

    expected_data = {
        "status": "accepted",
        "username": "test-username",
        "id": participant_id,
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
        "livekit_identity": participant_id,
    }
    mock_cache.set.assert_called_once_with(
        "mocked_cache_key", expected_data, timeout=60
    )
    lobby_service._index_touch.assert_called_once_with(room.id)
    lobby_service._get_cache_key.assert_called_once_with(room.id, participant_id)


def test_clear_room_cache(settings, lobby_service):
    """Test clearing room cache actually removes entries from cache."""

    settings.LOBBY_KEY_PREFIX = "test-lobby"
    settings.LOBBY_WAITING_TIMEOUT = 10000
    settings.LOBBY_ACCEPTED_TIMEOUT = 10000
    settings.LOBBY_DENIED_TIMEOUT = 10000

    room_id = uuid.uuid4()

    cache.set(
        f"test-lobby_{room_id!s}_participant1",
        LobbyParticipant(
            status=LobbyParticipantStatus.WAITING,
            username="participant1",
            id="participant1",
            color="#123456",
            entered_at="2025-01-01T10:00:00+00:00",
        ),
        timeout=settings.LOBBY_WAITING_TIMEOUT,
    )
    cache.set(
        f"test-lobby_{room_id!s}_participant2",
        LobbyParticipant(
            status=LobbyParticipantStatus.ACCEPTED,
            username="participant2",
            id="participant2",
            color="#123456",
            entered_at="2025-01-01T10:00:00+00:00",
        ),
        timeout=settings.LOBBY_ACCEPTED_TIMEOUT,
    )
    cache.set(
        f"test-lobby_{room_id!s}_participant3",
        LobbyParticipant(
            status=LobbyParticipantStatus.DENIED,
            username="participant3",
            id="participant3",
            color="#123456",
            entered_at="2025-01-01T10:00:00+00:00",
        ),
        timeout=settings.LOBBY_DENIED_TIMEOUT,
    )

    for participant_id in ("participant1", "participant2", "participant3"):
        lobby_service._index_add(room_id, participant_id)

    lobby_service.clear_room_cache(room_id)

    assert cache.keys(f"test-lobby_{room_id!s}_*") == []
    assert lobby_service._index_members(room_id) == frozenset()


def test_clear_room_empty(settings, lobby_service):
    """Test clearing room cache when it's already empty."""

    settings.LOBBY_KEY_PREFIX = "test-lobby"
    room_id = uuid.uuid4()

    assert cache.keys(f"test-lobby_{room_id!s}_*") == []
    lobby_service.clear_room_cache(room_id)
    assert cache.keys(f"test-lobby_{room_id!s}_*") == []


def test_clear_participant_cache(lobby_service, settings):
    """Test clearing a specific participant entry from cache."""
    room_id = uuid.uuid4()
    participant_id = "test-participant-id"

    cache_key = f"{django_settings.LOBBY_KEY_PREFIX}_{room_id!s}_{participant_id}"
    participant_data = {
        "status": "waiting",
        "username": "test-username",
        "id": participant_id,
        "color": "#123456",
        "entered_at": "2025-01-01T10:00:00+00:00",
    }
    cache.set(cache_key, participant_data, timeout=settings.LOBBY_WAITING_TIMEOUT)
    lobby_service._index_add(room_id, participant_id)
    assert cache.get(cache_key) is not None
    assert participant_id in lobby_service._index_members(room_id)

    lobby_service.clear_participant_cache(room_id, participant_id)
    assert cache.get(cache_key) is None
    assert participant_id not in lobby_service._index_members(room_id)


def test_clear_participant_cache_nonexistent(lobby_service):
    """Test clearing a participant that doesn't exist in cache."""
    room_id = uuid.uuid4()
    participant_id = "nonexistent-participant"

    cache_key = f"{django_settings.LOBBY_KEY_PREFIX}_{room_id!s}_{participant_id}"
    assert cache.get(cache_key) is None

    lobby_service.clear_participant_cache(room_id, participant_id)

    assert cache.get(cache_key) is None


def test_index_add_members_remove_roundtrip(lobby_service, settings):
    """The room index records, lists and forgets participant ids."""
    room_id = uuid.uuid4()

    assert lobby_service._index_members(room_id) == frozenset()

    lobby_service._index_add(room_id, "participant1")
    lobby_service._index_add(room_id, "participant2")

    assert sorted(lobby_service._index_members(room_id)) == [
        "participant1",
        "participant2",
    ]

    # The index carries a backstop TTL so abandoned rooms cannot leak it.
    ttl = lobby_service._redis().ttl(lobby_service._get_index_key(room_id))
    assert 0 < ttl <= settings.LOBBY_ACCEPTED_TIMEOUT

    lobby_service._index_remove(room_id, "participant1")
    assert lobby_service._index_members(room_id) == frozenset(["participant2"])


@mock.patch("core.utils.notify_participants")
def test_enter_registers_participant_in_room_index(
    mock_notify, lobby_service, participant_id, username
):
    """Entering the lobby must index the participant id for the room."""
    room_id = uuid.uuid4()

    participant = lobby_service._create_participant(username, AnonymousUser())
    lobby_service._save_participant(room_id, participant)

    assert lobby_service._index_members(room_id) == frozenset([participant.id])


def test_list_waiting_participants_prunes_stale_index_ids(settings, lobby_service):
    """Indexed ids whose cache entry expired are pruned and not listed."""
    settings.LOBBY_KEY_PREFIX = "test-lobby-prune"
    room_id = uuid.uuid4()

    cache.set(
        f"test-lobby-prune_{room_id!s}_participant1",
        {
            "id": "participant1",
            "username": "user1",
            "status": "waiting",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
        timeout=100,
    )
    lobby_service._index_add(room_id, "participant1")
    # participant2 is indexed but its cache entry has expired.
    lobby_service._index_add(room_id, "participant2")

    result = lobby_service.list_waiting_participants(room_id)

    assert [participant["id"] for participant in result] == ["participant1"]
    assert lobby_service._index_members(room_id) == frozenset(["participant1"])


def test_refresh_waiting_status_rearms_room_index_ttl(lobby_service, participant_id):
    """A lone waiter's polling must keep the room index alive.

    Regression test: the index backstop TTL is only armed at enter() time,
    so a participant whose rolling WAITING refreshes outlast it would keep
    their entry alive while silently vanishing from the moderator list.
    Refreshing the waiting status must therefore re-arm the index TTL.
    """
    room_id = uuid.uuid4()
    lobby_service._index_add(room_id, participant_id)

    index_key = lobby_service._get_index_key(room_id)
    redis_client = lobby_service._redis()
    redis_client.expire(index_key, 10)
    assert redis_client.ttl(index_key) <= 10

    lobby_service.refresh_waiting_status(room_id, participant_id)

    assert redis_client.ttl(index_key) > 10
    assert lobby_service._index_members(room_id) == frozenset([participant_id])


@pytest.mark.parametrize(
    "cached_status",
    [None, LobbyParticipantStatus.WAITING, LobbyParticipantStatus.ACCEPTED],
)
def test_bypass_clears_lobby_admission_before_room_becomes_restricted(
    lobby_service, cached_status
):
    """Bypass writes no admission; later restricted entry requires approval."""
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    user = AnonymousUser()
    participant_id = None
    if cached_status is not None:
        participant_id = str(uuid.uuid4())
        participant = LobbyParticipant(
            status=cached_status,
            username="Guest",
            id=participant_id,
            color="#123456",
            entered_at="2025-01-01T10:00:00+00:00",
        )
        lobby_service._save_participant(room.id, participant)

    with (
        mock.patch.object(
            utils, "generate_livekit_config", return_value={"token": "test"}
        ) as generate_config,
        mock.patch.object(lobby_service, "_notify_entry_request") as notify,
        mock.patch.object(
            lobby_service, "_save_participant", wraps=lobby_service._save_participant
        ) as save,
        mock.patch.object(
            lobby_service,
            "clear_participant_cache",
            wraps=lobby_service.clear_participant_cache,
        ) as clear,
    ):
        admitted, config = lobby_service.request_entry(
            room, user, "Guest", participant_id=participant_id
        )
        assert admitted.status == LobbyParticipantStatus.ACCEPTED
        assert config == {"token": "test"}
        assert lobby_service._get_participant(room.id, admitted.id) is None
        assert admitted.id not in lobby_service._index_members(room.id)
        notify.assert_not_called()
        save.assert_not_called()
        if cached_status is None:
            clear.assert_not_called()
        else:
            clear.assert_called_once_with(room.id, participant_id)

        room.access_level = RoomAccessLevel.RESTRICTED
        generate_config.reset_mock()
        waiting, config = lobby_service.request_entry(
            room, user, "Guest", participant_id=admitted.id
        )

        assert waiting.status == LobbyParticipantStatus.WAITING
        assert config is None
        generate_config.assert_not_called()
        notify.assert_called_once_with(str(room.id))
        save.assert_called_once_with(room.id, waiting)
        cached = lobby_service._get_participant(room.id, waiting.id)
        assert cached is not None
        assert cached.status == LobbyParticipantStatus.WAITING
        assert waiting.id in lobby_service._index_members(room.id)


def _accept_entry(lobby_service, room_id, user, username="Guest"):
    """Create, save and accept a lobby entry for `user`, as the real flow does."""
    participant = lobby_service._create_participant(username, user)
    lobby_service._save_participant(room_id, participant)
    return lobby_service.handle_participant_entry(
        room_id, participant.id, allow_entry=True
    )


def test_create_participant_binds_authenticated_user_sub(lobby_service, username):
    """Authenticated users join LiveKit under their `sub`, not their participant id."""
    user = UserFactory()

    participant = lobby_service._create_participant(username, user)

    assert participant.livekit_identity == str(user.sub)
    assert participant.id != str(user.sub)


@pytest.mark.parametrize("presenter", ["another_user", "anonymous"])
@mock.patch("core.services.lobby.LobbyService._notify_entry_request")
@mock.patch("core.utils.generate_livekit_config")
def test_request_entry_ignores_entry_bound_to_another_identity(
    mock_generate_config, mock_notify, lobby_service, presenter
):
    """An admission is bound to the LiveKit identity it was granted to.

    Presenting someone else's participant id, even an accepted one, starts a
    fresh request instead of joining under the other person's admission.
    """
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    admitted = _accept_entry(lobby_service, room.id, UserFactory())
    user = UserFactory() if presenter == "another_user" else AnonymousUser()

    participant, livekit_config = lobby_service.request_entry(
        room, user, "Guest", participant_id=admitted.id
    )

    assert participant.id != admitted.id
    assert participant.status == LobbyParticipantStatus.WAITING
    assert livekit_config is None
    mock_generate_config.assert_not_called()
    mock_notify.assert_called_once_with(str(room.id))
    # The other person's admission is left untouched
    assert lobby_service._get_participant(room.id, admitted.id) == admitted


@mock.patch("core.services.lobby.LobbyService._notify_entry_request")
@mock.patch("core.utils.generate_livekit_config")
def test_request_entry_ignores_legacy_entry_of_authenticated_user(
    mock_generate_config, mock_notify, lobby_service, participant_id
):
    """Entries cached before `livekit_identity` existed are assumed anonymous.

    An authenticated user presenting one starts a fresh request, so every
    admission they can use is bound to their `sub` and revocable by it.
    """
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    cache.set(
        lobby_service._get_cache_key(room.id, participant_id),
        {
            "id": participant_id,
            "username": "Guest",
            "status": "accepted",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )

    participant, livekit_config = lobby_service.request_entry(
        room, user, "Guest", participant_id=participant_id
    )

    assert participant.id != participant_id
    assert participant.status == LobbyParticipantStatus.WAITING
    assert participant.livekit_identity == str(user.sub)
    assert livekit_config is None
    mock_generate_config.assert_not_called()


def test_clear_participants_by_livekit_identity_authenticated_user(lobby_service):
    """Every entry bound to a user's `sub` is revoked, whatever its participant id.

    Regression test: removal used to clear the entry keyed by the LiveKit
    identity, which only matches anonymous users. An authenticated user's
    entry, keyed by a random participant id, survived and kept its admission.
    """
    room_id = uuid.uuid4()
    user = UserFactory()

    # One entry per device, each with its own participant id
    laptop = _accept_entry(lobby_service, room_id, user)
    phone = _accept_entry(lobby_service, room_id, user)
    other_user = _accept_entry(lobby_service, room_id, UserFactory())
    anonymous = _accept_entry(lobby_service, room_id, AnonymousUser())

    lobby_service.clear_participants_by_livekit_identity(room_id, str(user.sub))

    assert lobby_service._get_participant(room_id, laptop.id) is None
    assert lobby_service._get_participant(room_id, phone.id) is None
    assert lobby_service._get_participant(room_id, other_user.id) == other_user
    assert lobby_service._get_participant(room_id, anonymous.id) == anonymous
    assert lobby_service._index_members(room_id) == frozenset(
        [other_user.id, anonymous.id]
    )


def test_clear_participants_by_livekit_identity_legacy_entry(
    lobby_service, participant_id
):
    """Entries cached before `livekit_identity` existed match on their participant id."""
    room_id = uuid.uuid4()
    cache.set(
        lobby_service._get_cache_key(room_id, participant_id),
        {
            "id": participant_id,
            "username": "Guest",
            "status": "accepted",
            "color": "#123456",
            "entered_at": "2025-01-01T10:00:00+00:00",
        },
    )
    lobby_service._index_add(room_id, participant_id)

    lobby_service.clear_participants_by_livekit_identity(room_id, participant_id)

    assert lobby_service._get_participant(room_id, participant_id) is None
    assert lobby_service._index_members(room_id) == frozenset()


def test_clear_participants_by_livekit_identity_no_match(lobby_service):
    """Nothing is cleared when no entry is bound to the identity."""
    room_id = uuid.uuid4()

    # Empty room
    lobby_service.clear_participants_by_livekit_identity(room_id, "unknown")

    entry = _accept_entry(lobby_service, room_id, UserFactory())
    lobby_service.clear_participants_by_livekit_identity(room_id, "unknown")

    assert lobby_service._get_participant(room_id, entry.id) == entry
    assert lobby_service._index_members(room_id) == frozenset([entry.id])


def test_clear_participants_by_livekit_identity_without_room_index(lobby_service):
    """An anonymous admission is revoked even if the room index was lost."""
    room_id = uuid.uuid4()
    anonymous = _accept_entry(lobby_service, room_id, AnonymousUser())
    lobby_service._redis().delete(lobby_service._get_index_key(room_id))

    lobby_service.clear_participants_by_livekit_identity(room_id, anonymous.id)

    assert lobby_service._get_participant(room_id, anonymous.id) is None


def test_clear_participants_by_livekit_identity_skips_corrupted_entry(
    lobby_service,
):
    """A corrupted entry in the room index does not prevent revocation."""
    room_id = uuid.uuid4()
    user = UserFactory()
    cache.set(lobby_service._get_cache_key(room_id, "corrupted"), {"id": "corrupted"})
    lobby_service._index_add(room_id, "corrupted")
    entry = _accept_entry(lobby_service, room_id, user)

    lobby_service.clear_participants_by_livekit_identity(room_id, str(user.sub))

    assert lobby_service._get_participant(room_id, entry.id) is None
    assert entry.id not in lobby_service._index_members(room_id)
