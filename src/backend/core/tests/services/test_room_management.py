"""Tests for the RoomManagement service."""

# pylint: disable=redefined-outer-name,unused-argument

from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test.utils import override_settings

import aiohttp
import pytest
from livekit.api import TwirpError
from livekit.protocol.models import ParticipantInfo, ParticipantPermission
from livekit.protocol.room import ListParticipantsResponse

from core.factories import RoomFactory
from core.models import Room, RoomAccessLevel
from core.services.room_management import (
    RoomManagement,
    RoomManagementException,
    RoomNotFoundException,
)
from core.services.sip_management import SIPException, SIPManagement


@pytest.fixture
def livekit(local_cache):
    """A mocked LiveKit client over a local cache, every room empty."""
    with mock.patch(
        "core.services.room_management.utils.create_livekit_client"
    ) as create:
        client = mock.AsyncMock()
        client.room.list_participants.return_value = ListParticipantsResponse()
        create.return_value = client
        yield client


@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_delete_room_calls_livekit(mock_create_livekit_client):
    """DeleteRoom is forwarded to the LiveKit API."""
    mock_api = mock.MagicMock()
    mock_api.room.delete_room = mock.AsyncMock()
    mock_api.aclose = mock.AsyncMock()
    mock_create_livekit_client.return_value = mock_api

    RoomManagement.delete_room("room-abc")

    mock_api.room.delete_room.assert_awaited_once()
    request = mock_api.room.delete_room.await_args.args[0]
    assert request.room == "room-abc"
    mock_api.aclose.assert_awaited_once()


@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_delete_room_raises_not_found(mock_create_livekit_client):
    """Missing rooms raise RoomNotFoundException."""
    mock_api = mock.MagicMock()
    mock_api.room.delete_room = mock.AsyncMock(
        side_effect=TwirpError("not_found", "room not found", status=404)
    )
    mock_api.aclose = mock.AsyncMock()
    mock_create_livekit_client.return_value = mock_api

    with pytest.raises(RoomNotFoundException):
        RoomManagement.delete_room("missing-room")

    mock_api.aclose.assert_awaited_once()


@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_delete_room_raises_management_exception(mock_create_livekit_client):
    """Unexpected Twirp errors raise RoomManagementException."""
    mock_api = mock.MagicMock()
    mock_api.room.delete_room = mock.AsyncMock(
        side_effect=TwirpError("internal", "boom", status=500)
    )
    mock_api.aclose = mock.AsyncMock()
    mock_create_livekit_client.return_value = mock_api

    with pytest.raises(RoomManagementException):
        RoomManagement.delete_room("room-abc")

    mock_api.aclose.assert_awaited_once()


def test_get_participants_counts_and_names_them(livekit):
    """Everyone is counted, and the ones who gave a name are named."""
    livekit.room.list_participants.return_value = ListParticipantsResponse(
        participants=[
            ParticipantInfo(name="Zora"),
            ParticipantInfo(name="Neel"),
            ParticipantInfo(name=""),
        ]
    )

    assert RoomManagement.get_participants("room-abc") == {
        "count": 3,
        "names": ["Zora", "Neel"],
    }

    request = livekit.room.list_participants.await_args.args[0]
    assert request.room == "room-abc"
    livekit.aclose.assert_awaited_once()


def test_get_participants_leaves_out_machines(livekit):
    """A recorder and an agent are in the room and are not people."""
    livekit.room.list_participants.return_value = ListParticipantsResponse(
        participants=[
            ParticipantInfo(name="Zora"),
            ParticipantInfo(name="egress", kind=ParticipantInfo.Kind.EGRESS),
            ParticipantInfo(name="agent", kind=ParticipantInfo.Kind.AGENT),
            ParticipantInfo(
                name="recorder", permission=ParticipantPermission(recorder=True)
            ),
            ParticipantInfo(
                name="assistant", permission=ParticipantPermission(agent=True)
            ),
            ParticipantInfo(name="phone", kind=ParticipantInfo.Kind.SIP),
        ]
    )

    assert RoomManagement.get_participants("room-abc") == {
        "count": 2,
        "names": ["Zora", "phone"],
    }


def test_get_participants_of_a_room_livekit_does_not_know(livekit):
    """A room LiveKit has never created has nobody in it."""
    livekit.room.list_participants.side_effect = TwirpError(
        "not_found", "room not found", status=404
    )

    assert RoomManagement.get_participants("room-abc") == {"count": 0, "names": []}

    livekit.aclose.assert_awaited_once()


@pytest.mark.parametrize(
    "error",
    [
        TwirpError("internal", "boom", status=500),
        aiohttp.ClientConnectorError(mock.Mock(), OSError("connection refused")),
    ],
)
def test_get_participants_raises_management_exception(livekit, error):
    """A refusal and an unreachable server both fail the same way."""
    livekit.room.list_participants.side_effect = error

    with pytest.raises(RoomManagementException):
        RoomManagement.get_participants("room-abc")

    livekit.aclose.assert_awaited_once()


def test_get_participants_is_read_once_for_everyone_waiting(livekit):
    """The join screen polls, so the answer is cached rather than asked twice."""
    RoomManagement.get_participants("room-abc")
    RoomManagement.get_participants("room-abc")

    assert livekit.room.list_participants.await_count == 1


def test_get_participants_of_two_rooms_are_cached_apart(livekit):
    """One meeting's answer is never served for another."""
    RoomManagement.get_participants("room-abc")
    RoomManagement.get_participants("room-def")

    assert livekit.room.list_participants.await_count == 2


def test_get_participants_one_caller_refreshes_an_expired_answer(livekit):
    """The lock expires once, so the callers behind it read the last answer."""
    RoomManagement.get_participants("room-abc")
    cache.delete("room_participants_room-abc_lock")

    for _ in range(4):
        RoomManagement.get_participants("room-abc")

    assert livekit.room.list_participants.await_count == 2


@override_settings(ROOM_PARTICIPANTS_CACHE_SECONDS=0)
def test_get_participants_cache_can_be_turned_off(livekit):
    """A zero hold sends every call through to LiveKit."""
    RoomManagement.get_participants("room-abc")
    RoomManagement.get_participants("room-abc")

    assert livekit.room.list_participants.await_count == 2


def test_get_participants_caches_a_failure(livekit):
    """A LiveKit that failed is not asked again by everyone else waiting."""
    livekit.room.list_participants.side_effect = TwirpError(
        "internal", "boom", status=500
    )

    for _ in range(2):
        with pytest.raises(RoomManagementException):
            RoomManagement.get_participants("room-abc")

    assert livekit.room.list_participants.await_count == 1


@pytest.mark.django_db(transaction=True)
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
@mock.patch.object(RoomManagement, "delete_room")
def test_soft_delete_commits_before_closing_livekit_room(mock_delete_room, _):
    """The deletion is committed before the LiveKit room is closed, so the
    room_started webhook of a participant reconnecting right away sees it."""
    room = RoomFactory()

    def assert_deletion_committed(room_name):
        assert connection.in_atomic_block is False
        assert Room.all_objects.get(id=room_name).is_deleted

    mock_delete_room.side_effect = assert_deletion_committed

    RoomManagement.soft_delete(room)

    mock_delete_room.assert_called_once_with(str(room.id))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "error",
    [
        RoomManagementException("Could not delete room"),
        ConnectionError("LiveKit is unreachable"),
    ],
)
@mock.patch.object(SIPManagement, "delete_dispatch_rule", return_value=False)
@mock.patch.object(RoomManagement, "delete_room")
def test_soft_delete_failure_rolls_back_and_can_be_retried(mock_delete_room, _, error):
    """A failed soft delete leaves the room untouched, in database and in memory,
    so it can be retried."""
    room = RoomFactory()
    mock_delete_room.side_effect = error

    with pytest.raises(type(error)):
        RoomManagement.soft_delete(room)

    assert room.deleted_at is None
    assert Room.objects.filter(id=room.id).exists()

    mock_delete_room.side_effect = None
    RoomManagement.soft_delete(room)

    assert mock_delete_room.call_count == 2
    assert room.deleted_at is not None
    assert Room.all_objects.get(id=room.id).deleted_at is not None
    assert Room.objects.filter(id=room.id).exists() is False


@pytest.mark.django_db
@pytest.mark.parametrize("sip_setting", ["ROOM_TELEPHONY_ENABLED", "ROOMKIT_ENABLED"])
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
@mock.patch.object(
    RoomManagement,
    "delete_room",
    side_effect=RoomNotFoundException("Room does not exist"),
)
def test_soft_delete_room_not_live_deletes_dispatch_rule(
    mock_delete_room, mock_delete_dispatch_rule, sip_setting, settings
):
    """A roomkit join creates the dispatch rule before any LiveKit room exists."""
    settings.ROOM_TELEPHONY_ENABLED = False
    settings.ROOMKIT_ENABLED = False
    setattr(settings, sip_setting, True)
    room = RoomFactory()

    RoomManagement.soft_delete(room)

    mock_delete_room.assert_called_once_with(str(room.id))
    mock_delete_dispatch_rule.assert_called_once_with(room.id)
    assert Room.all_objects.get(id=room.id).is_deleted


@pytest.mark.django_db
def test_soft_delete_live_room_deletes_dispatch_rule_before_closing_it(settings):
    """The dispatch rule is deleted before the LiveKit room is closed."""
    settings.ROOM_TELEPHONY_ENABLED = True
    room = RoomFactory()
    calls = mock.Mock()

    with (
        mock.patch.object(RoomManagement, "delete_room", calls.delete_room),
        mock.patch.object(
            SIPManagement, "delete_dispatch_rule", calls.delete_dispatch_rule
        ),
    ):
        RoomManagement.soft_delete(room)

    assert calls.mock_calls == [
        mock.call.delete_dispatch_rule(room.id),
        mock.call.delete_room(str(room.id)),
    ]


@pytest.mark.django_db
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
@mock.patch.object(RoomManagement, "delete_room")
def test_soft_delete_sip_disabled_skips_dispatch_rule(
    mock_delete_room, mock_delete_dispatch_rule, settings
):
    """Without telephony nor roomkit, no dispatch rule is looked up."""
    settings.ROOM_TELEPHONY_ENABLED = False
    settings.ROOMKIT_ENABLED = False
    room = RoomFactory()

    RoomManagement.soft_delete(room)

    mock_delete_room.assert_called_once_with(str(room.id))
    mock_delete_dispatch_rule.assert_not_called()
    assert Room.all_objects.get(id=room.id).is_deleted


@pytest.mark.django_db
@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
@mock.patch.object(
    SIPManagement,
    "delete_dispatch_rule",
    side_effect=SIPException("Could not delete dispatch rules"),
)
@mock.patch.object(RoomManagement, "delete_room")
def test_soft_delete_dispatch_rule_failure_rolls_back(
    mock_delete_room, mock_delete_dispatch_rule, mock_ensure_dispatch_rule, settings
):
    """A dispatch rule that can't be deleted fails the soft delete like a LiveKit
    room that can't be closed: it is rolled back so it can be retried, and the
    LiveKit room is left open."""
    settings.ROOMKIT_ENABLED = True
    room = RoomFactory()

    with pytest.raises(RoomManagementException):
        RoomManagement.soft_delete(room)

    mock_delete_room.assert_not_called()
    mock_delete_dispatch_rule.assert_called_once_with(room.id)
    mock_ensure_dispatch_rule.assert_not_called()
    assert room.deleted_at is None
    assert Room.objects.filter(id=room.id).exists()


@pytest.mark.django_db
@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
@mock.patch.object(SIPManagement, "delete_dispatch_rule", return_value=True)
@mock.patch.object(
    RoomManagement,
    "delete_room",
    side_effect=RoomManagementException("Could not delete room"),
)
def test_soft_delete_room_close_failure_restores_dispatch_rule(
    _, __, mock_ensure_dispatch_rule, settings
):
    """A LiveKit room that can't be closed rolls the deletion back, including
    its dispatch rule, so phone callers can still join the room with its PIN."""
    settings.ROOM_TELEPHONY_ENABLED = True
    room = RoomFactory()

    with pytest.raises(RoomManagementException, match="Could not delete room"):
        RoomManagement.soft_delete(room)

    mock_ensure_dispatch_rule.assert_called_once_with(room)
    assert room.deleted_at is None
    assert Room.objects.filter(id=room.id).exists()


@pytest.mark.django_db
@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
@mock.patch.object(SIPManagement, "delete_dispatch_rule", return_value=False)
@mock.patch.object(
    RoomManagement,
    "delete_room",
    side_effect=RoomManagementException("Could not delete room"),
)
def test_soft_delete_room_close_failure_without_rule_skips_restore(
    _, __, mock_ensure_dispatch_rule, settings
):
    """A room that had no dispatch rule does not get one on rollback, as nothing
    would ever delete it."""
    settings.ROOMKIT_ENABLED = True
    room = RoomFactory()

    with pytest.raises(RoomManagementException):
        RoomManagement.soft_delete(room)

    mock_ensure_dispatch_rule.assert_not_called()
    assert room.deleted_at is None


@pytest.mark.django_db
@mock.patch.object(
    SIPManagement,
    "ensure_dispatch_rule",
    side_effect=SIPException("Could not create dispatch rule"),
)
@mock.patch.object(SIPManagement, "delete_dispatch_rule", return_value=True)
@mock.patch.object(
    RoomManagement,
    "delete_room",
    side_effect=RoomManagementException("Could not delete room"),
)
def test_soft_delete_restore_failure_raises_original_error(
    _, __, ___, settings, caplog
):
    """A dispatch rule that can't be restored is logged without hiding the error
    that caused the rollback."""
    settings.ROOM_TELEPHONY_ENABLED = True
    room = RoomFactory()

    with pytest.raises(RoomManagementException, match="Could not delete room"):
        RoomManagement.soft_delete(room)

    assert f"Could not restore dispatch rule for room {room.id}" in caplog.text
    assert room.deleted_at is None
    assert Room.objects.filter(id=room.id).exists()


@pytest.mark.parametrize("encryption_mode", ["none", "basic"])
@mock.patch.object(RoomManagement, "update_metadata")
def test_sync_room_metadata_pushes_room_settings(mock_update_metadata, encryption_mode):
    """The room's configuration, access level and encryption mode are forwarded
    to LiveKit."""
    room = RoomFactory.build(
        access_level=RoomAccessLevel.RESTRICTED,
        configuration={"everyone_can_mute": True},
        encryption_mode=encryption_mode,
    )

    assert RoomManagement.sync_room_metadata(room) is True

    mock_update_metadata.assert_called_once_with(
        room_name=str(room.id),
        metadata={
            "configuration": {"everyone_can_mute": True},
            "access_level": RoomAccessLevel.RESTRICTED,
            "encryption_mode": encryption_mode,
        },
    )


@pytest.mark.parametrize("exception", [RoomNotFoundException, RoomManagementException])
@mock.patch.object(RoomManagement, "update_metadata")
def test_sync_room_metadata_reports_unsynced_room(mock_update_metadata, exception):
    """A room that is not live, or that LiveKit fails to update, is reported
    without raising."""
    mock_update_metadata.side_effect = exception
    room = RoomFactory.build()

    assert RoomManagement.sync_room_metadata(room) is False

    mock_update_metadata.assert_called_once()


@pytest.mark.parametrize("is_live", [True, False])
@pytest.mark.parametrize(
    ("telephony_enabled", "roomkit_enabled"), [(True, False), (False, True)]
)
@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
def test_sync_dispatch_rule_encrypted_room(  # noqa: PLR0913, PLR0917
    mock_delete_dispatch_rule,
    mock_ensure_dispatch_rule,
    telephony_enabled,
    roomkit_enabled,
    is_live,
    settings,
):  # pylint: disable=too-many-arguments, too-many-positional-arguments
    """The dispatch rule of an encrypted room is deleted, live or not, so that
    its PIN no longer lets a SIP device in."""
    settings.ROOM_TELEPHONY_ENABLED = telephony_enabled
    settings.ROOMKIT_ENABLED = roomkit_enabled
    room = RoomFactory.build(encryption_mode="basic")

    RoomManagement.sync_dispatch_rule(room, is_live=is_live)

    mock_delete_dispatch_rule.assert_called_once_with(room.id)
    mock_ensure_dispatch_rule.assert_not_called()


@pytest.mark.parametrize(
    ("telephony_enabled", "roomkit_enabled"), [(True, False), (False, True)]
)
@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
def test_sync_dispatch_rule_live_room_not_encrypted(
    mock_delete_dispatch_rule,
    mock_ensure_dispatch_rule,
    telephony_enabled,
    roomkit_enabled,
    settings,
):
    """A live room that is not encrypted gets its dispatch rule, without waiting
    to be started again."""
    settings.ROOM_TELEPHONY_ENABLED = telephony_enabled
    settings.ROOMKIT_ENABLED = roomkit_enabled
    room = RoomFactory.build()

    RoomManagement.sync_dispatch_rule(room, is_live=True)

    mock_ensure_dispatch_rule.assert_called_once_with(room)
    mock_delete_dispatch_rule.assert_not_called()


@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
def test_sync_dispatch_rule_idle_room_not_encrypted(
    mock_delete_dispatch_rule, mock_ensure_dispatch_rule, settings
):
    """A room that is not live gets no dispatch rule: it is created when it starts."""
    settings.ROOM_TELEPHONY_ENABLED = True
    room = RoomFactory.build()

    RoomManagement.sync_dispatch_rule(room, is_live=False)

    mock_ensure_dispatch_rule.assert_not_called()
    mock_delete_dispatch_rule.assert_not_called()


@pytest.mark.parametrize("encryption_mode", ["none", "basic"])
@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
def test_sync_dispatch_rule_sip_disabled(
    mock_delete_dispatch_rule, mock_ensure_dispatch_rule, encryption_mode, settings
):
    """Without telephony nor roomkit, no dispatch rule is touched."""
    settings.ROOM_TELEPHONY_ENABLED = False
    settings.ROOMKIT_ENABLED = False
    room = RoomFactory.build(encryption_mode=encryption_mode)

    RoomManagement.sync_dispatch_rule(room, is_live=True)

    mock_ensure_dispatch_rule.assert_not_called()
    mock_delete_dispatch_rule.assert_not_called()


@pytest.mark.parametrize("encryption_mode", ["none", "basic"])
@mock.patch.object(
    SIPManagement, "ensure_dispatch_rule", side_effect=SIPException("LiveKit down")
)
@mock.patch.object(
    SIPManagement, "delete_dispatch_rule", side_effect=SIPException("LiveKit down")
)
def test_sync_dispatch_rule_failure_is_swallowed(
    mock_delete_dispatch_rule,
    mock_ensure_dispatch_rule,
    encryption_mode,
    settings,
    caplog,
):
    """A dispatch rule that cannot be synced is logged, without raising."""
    settings.ROOM_TELEPHONY_ENABLED = True
    room = RoomFactory.build(encryption_mode=encryption_mode)

    RoomManagement.sync_dispatch_rule(room, is_live=True)

    assert mock_delete_dispatch_rule.called or mock_ensure_dispatch_rule.called
    assert f"Failed to sync the dispatch rule of room {room.id}" in caplog.text
