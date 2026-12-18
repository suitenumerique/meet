"""Tests for the RoomManagement service."""

import logging
from unittest import mock

from django.db import connection

import aiohttp
import pytest
from asgiref.sync import async_to_sync
from livekit.api import TwirpError
from livekit.protocol.models import Room as LiveKitRoom  # pylint: disable=E0611
from livekit.protocol.room import (  # pylint: disable=E0611
    CreateRoomRequest,
    ListRoomsRequest,
    ListRoomsResponse,
)

from core.factories import RoomFactory
from core.livekit.exceptions import (
    LiveKitClusterUnavailableError,
    LiveKitRoomCreationError,
)
from core.models import Placement, Room, RoomAccessLevel
from core.services.room_management import (
    RoomManagement,
    RoomManagementException,
    RoomNotFoundException,
)
from core.services.sip_management import SIPException, SIPManagement
from core.tests.utils import live_room_client, livekit_room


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


@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_sync_room_metadata_unreachable_livekit(mock_create_livekit_client, caplog):
    """A LiveKit cluster that cannot be reached never fails the request that
    pushes a room's settings to it."""
    client = mock.AsyncMock()
    client.room.list_rooms.side_effect = aiohttp.ClientConnectionError(
        "Connection refused"
    )
    mock_create_livekit_client.return_value = client
    room = RoomFactory.build()

    RoomManagement.sync_room_metadata(room)

    assert f"Failed to sync metadata to LiveKit for room {room.id}" in caplog.text
    client.aclose.assert_awaited_once()


ROOM_CALLS = [
    pytest.param(
        lambda room_name, **kwargs: RoomManagement.update_metadata(
            room_name, {"key": "value"}, **kwargs
        ),
        id="update_metadata",
    ),
    pytest.param(RoomManagement.delete_room, id="delete_room"),
]


@pytest.mark.django_db
@pytest.mark.parametrize("manage_room", ROOM_CALLS)
@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_room_managed_on_the_placed_cluster(
    mock_create_livekit_client,
    manage_room,
    two_livekit_clusters,
    django_assert_num_queries,
):
    """A LiveKit room is managed on the LiveKit cluster it is placed on."""
    _paris, lyon = two_livekit_clusters
    Placement.objects.create(room_name="room-abc", cluster="lyon")
    mock_create_livekit_client.return_value = live_room_client()

    with django_assert_num_queries(1):
        manage_room("room-abc")

    mock_create_livekit_client.assert_called_once_with(cluster=lyon)


@pytest.mark.django_db
@pytest.mark.parametrize("manage_room", ROOM_CALLS)
@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_room_managed_on_the_given_cluster(
    mock_create_livekit_client,
    manage_room,
    two_livekit_clusters,
    django_assert_num_queries,
):
    """A LiveKit room is managed on the cluster given, whatever its placement."""
    paris, _lyon = two_livekit_clusters
    Placement.objects.create(room_name="room-abc", cluster="lyon")
    mock_create_livekit_client.return_value = live_room_client()

    with django_assert_num_queries(0):
        manage_room("room-abc", cluster=paris)

    mock_create_livekit_client.assert_called_once_with(cluster=paris)


def livekit_client(create_room):
    """Return a fake LiveKit API client whose room service creates rooms with
    this mock."""
    client = mock.MagicMock()
    client.room.create_room = create_room
    client.aclose = mock.AsyncMock()
    return client


@pytest.mark.real_livekit_room_creation
@pytest.mark.parametrize(
    ("encryption_mode", "metadata"),
    (
        (None, ""),
        ("none", '{"encryption_mode": "none"}'),
        ("basic", '{"encryption_mode": "basic"}'),
    ),
)
@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_create_room(
    create_livekit_client, encryption_mode, metadata, two_livekit_clusters
):
    """A LiveKit room is created on its cluster, advertising its encryption mode
    when it has one, and returned as the cluster describes it, with its SID and
    the time the cluster created it."""
    _paris, lyon = two_livekit_clusters
    create_room = mock.AsyncMock(
        return_value=livekit_room("RM_new", name="my-room", creation_time_ms=1234)
    )
    client = livekit_client(create_room)
    create_livekit_client.return_value = client

    assert RoomManagement.create_room(
        "my-room", cluster=lyon, encryption_mode=encryption_mode
    ) == LiveKitRoom(sid="RM_new", name="my-room", creation_time_ms=1234)

    create_livekit_client.assert_called_once_with(cluster=lyon)
    create_room.assert_awaited_once_with(
        CreateRoomRequest(name="my-room", metadata=metadata)
    )
    client.aclose.assert_awaited_once()


@pytest.mark.real_livekit_room_creation
@pytest.mark.parametrize(
    "error",
    (
        TwirpError("unavailable", "no node available", status=503),
        TimeoutError(),
        aiohttp.ClientConnectionError("Connection refused"),
    ),
)
@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_create_room_failure(
    create_livekit_client, error, two_livekit_clusters, caplog
):
    """A cluster that cannot be reached, does not answer in time or answers with
    an error fails to create the LiveKit room, which is logged."""
    _paris, lyon = two_livekit_clusters
    client = livekit_client(mock.AsyncMock(side_effect=error))
    create_livekit_client.return_value = client

    with (
        caplog.at_level(logging.ERROR, logger="core.services.room_management"),
        pytest.raises(
            LiveKitRoomCreationError,
            match="LiveKit cluster lyon failed to create LiveKit room my-room",
        ) as raised,
    ):
        RoomManagement.create_room("my-room", cluster=lyon)

    assert raised.value.__cause__ is error
    client.aclose.assert_awaited_once()
    assert "LiveKit cluster lyon failed to create LiveKit room my-room" in caplog.text


@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_list_rooms(create_livekit_client, two_livekit_clusters):
    """The LiveKit rooms live on a cluster are all listed there, as the cluster
    describes them, and its client closed."""
    _paris, lyon = two_livekit_clusters
    listed = [
        livekit_room("RM_a", name="room-a"),
        livekit_room("RM_b", name="room-b", creation_time_ms=1234),
    ]
    client = mock.AsyncMock()
    client.room.list_rooms.return_value = ListRoomsResponse(rooms=listed)
    create_livekit_client.return_value = client

    assert async_to_sync(RoomManagement.list_rooms)(lyon) == listed

    create_livekit_client.assert_called_once_with(cluster=lyon, reconciling=True)
    client.room.list_rooms.assert_awaited_once_with(ListRoomsRequest())
    client.aclose.assert_awaited_once()


@pytest.mark.parametrize(
    "error",
    (
        TwirpError("unavailable", "no node available", status=503),
        TimeoutError(),
        aiohttp.ClientConnectionError("Connection refused"),
    ),
)
@mock.patch("core.services.room_management.utils.create_livekit_client")
def test_list_rooms_failure(create_livekit_client, error, two_livekit_clusters):
    """A cluster that cannot be reached, does not answer in time or answers with
    an error raises that error, for the caller to tell it apart, its client
    closed."""
    _paris, lyon = two_livekit_clusters
    client = mock.AsyncMock()
    client.room.list_rooms.side_effect = error
    create_livekit_client.return_value = client

    with pytest.raises(type(error)) as raised:
        async_to_sync(RoomManagement.list_rooms)(lyon)

    assert raised.value is error
    client.aclose.assert_awaited_once()


@pytest.mark.real_livekit_room_creation
def test_create_room_refused_by_breaker(refusing_cluster, fake_livekit_server, caplog):
    """A cluster whose circuit breaker is open fails to create a LiveKit room
    at once, without being called. This is logged as a warning, without the
    traceback logged for other failures, since it happens on every join of the
    rooms placed there."""
    calls = list(fake_livekit_server.paths)
    caplog.clear()

    with (
        caplog.at_level(logging.INFO, logger="core.services.room_management"),
        pytest.raises(
            LiveKitRoomCreationError,
            match=f"LiveKit cluster {refusing_cluster.name} failed to create "
            "LiveKit room my-room",
        ) as raised,
    ):
        RoomManagement.create_room("my-room", cluster=refusing_cluster)

    assert isinstance(raised.value.__cause__, LiveKitClusterUnavailableError)
    assert fake_livekit_server.paths == calls
    [record] = [
        record
        for record in caplog.records
        if record.name == "core.services.room_management"
    ]
    assert record.levelname == "WARNING"
    assert record.getMessage() == (
        f"LiveKit cluster {refusing_cluster.name} failed to create LiveKit room "
        "my-room: its circuit breaker refused the call"
    )
    assert record.exc_info is None


@pytest.mark.parametrize("manage_room", ROOM_CALLS)
def test_room_management_refused_by_breaker(
    manage_room, refusing_cluster, fake_livekit_server, caplog
):
    """A LiveKit room cannot be managed on a cluster whose circuit breaker is
    open, which is not called. This is logged as a warning, without the
    traceback logged for unexpected errors: the cluster failed to answer
    lately, which its breaker logged already."""
    calls = list(fake_livekit_server.paths)
    caplog.clear()

    with (
        caplog.at_level(logging.INFO, logger="core.services.room_management"),
        pytest.raises(RoomManagementException) as raised,
    ):
        manage_room("room-abc", cluster=refusing_cluster)

    assert not isinstance(raised.value, RoomNotFoundException)
    assert isinstance(raised.value.__cause__, LiveKitClusterUnavailableError)
    assert fake_livekit_server.paths == calls
    [record] = [record for record in caplog.records if record.name.startswith("core.")]
    assert record.name == "core.services.room_management"
    assert record.levelname == "WARNING"
    assert record.getMessage().endswith(
        f"room room-abc: LiveKit cluster {refusing_cluster.name} is unavailable: "
        "its circuit breaker refused the call."
    )
    assert record.exc_info is None
