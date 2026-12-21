"""
Test that a meeting ending closes its breakout session.
"""
# pylint: disable=W0621,W0613,W0212

import json
import time
from datetime import UTC, datetime
from unittest import mock

from django.test import override_settings

import pytest
from rest_framework.test import APIClient

from core.breakout.services import MediaServerError
from core.factories import RoomFactory, UserFactory, UserResourceAccessFactory
from core.models import BreakoutRoom, BreakoutSession
from core.services.livekit_events import ActionFailedError, LiveKitEventsService
from core.services.lobby import LobbyService
from core.services.sip_management import SIPException, SIPManagement

from .conftest import live_room

pytestmark = pytest.mark.django_db


@pytest.fixture
def service(settings):
    """A LiveKitEventsService with a test LiveKit configuration."""
    settings.LIVEKIT_CONFIGURATION = {
        "api_key": "test_api_key",
        "api_secret": "test_api_secret",
        "url": "https://test-livekit.example.com/",
    }
    return LiveKitEventsService()


def open_session(room):
    """Rows of an active session with two rooms."""
    session = BreakoutSession.objects.create(room=room)
    for index in range(2):
        BreakoutRoom.objects.create(
            session=session, name=f"Room {index + 1}", position=index
        )
    return session


def finished(service, room, created_at=None):
    """Deliver the meeting's room_finished event, by default sent now."""
    data = mock.MagicMock()
    data.room.name = str(room.id)
    data.created_at = int(time.time()) + 1 if created_at is None else created_at
    service._handle_room_finished(data)


@mock.patch.object(LobbyService, "clear_room_cache")
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
def test_handle_room_finished_late_keeps_a_split_opened_since(
    mock_delete_dispatch_rule, mock_clear_cache, livekit, service
):
    """A late room_finished, or LiveKit's retry of one, keeps a split the next
    meeting opened after LiveKit finished the room."""
    room = RoomFactory()
    session = open_session(room)

    finished(service, room, int(time.time()) - 30)

    session.refresh_from_db()
    assert session.is_active


@mock.patch.object(LobbyService, "clear_room_cache")
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
def test_handle_room_finished_closes_a_split_opened_in_its_second(
    mock_delete_dispatch_rule, mock_clear_cache, livekit, service
):
    """LiveKit sends whole seconds: a split opened within the finish's second closes."""
    room = RoomFactory()
    session = open_session(room)
    second = int(session.created_at.timestamp())
    BreakoutSession.objects.filter(pk=session.pk).update(
        created_at=datetime.fromtimestamp(second + 0.4, tz=UTC)
    )

    finished(service, room, second)

    session.refresh_from_db()
    assert not session.is_active


@mock.patch.object(LobbyService, "clear_room_cache")
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
def test_handle_room_finished_closes_breakout_session(
    mock_delete_dispatch_rule, mock_clear_cache, livekit, service
):
    """The meeting ending closes its split, and the next Open succeeds."""
    room = RoomFactory()
    owner = UserFactory()
    UserResourceAccessFactory(resource=room, user=owner, role="owner")
    session = open_session(room)

    finished(service, room)

    session.refresh_from_db()
    assert not session.is_active
    mock_clear_cache.assert_called_once_with(room.id)
    # The meeting's metadata went with its room: nothing is written to it.
    livekit.room.update_room_metadata.assert_not_awaited()

    client = APIClient()
    client.force_login(owner)
    response = client.post(
        f"/api/v1.0/rooms/{room.id!s}/breakout-sessions/",
        {
            "rooms": [
                {"name": "A", "participants": [{"identity": "alice"}]},
                {"name": "B", "participants": [{"identity": "bob"}]},
            ]
        },
        "json",
    )
    assert response.status_code == 201


def started(service, room, creation_time=None):
    """Deliver the meeting's room_started event, by default for a room created now."""
    data = mock.MagicMock()
    data.room.name = str(room.id)
    # Up to date, so the event syncs no encryption mode.
    data.room.metadata = json.dumps({"encryption_mode": room.encryption_mode})
    data.room.creation_time = (
        int(time.time()) + 1 if creation_time is None else creation_time
    )
    service._handle_room_started(data)


@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
def test_handle_room_started_closes_a_stale_breakout_session(
    mock_ensure_dispatch_rule, livekit, service
):
    """A room LiveKit reloads with its metadata ends the split and drops its key."""
    room = RoomFactory()
    session = open_session(room)
    livekit.room.list_rooms.return_value = live_room(
        json.dumps({"access_level": "public", "breakout": {"session_id": "s"}})
    )

    started(service, room)

    session.refresh_from_db()
    assert not session.is_active
    request = livekit.room.update_room_metadata.await_args.args[0]
    assert json.loads(request.metadata) == {"access_level": "public"}


@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
def test_handle_room_started_again_keeps_a_split_opened_since(
    mock_ensure_dispatch_rule, livekit, service
):
    """A late room_started, or LiveKit's retry of one, keeps a split opened after
    LiveKit created the room."""
    room = RoomFactory()
    creation_time = int(time.time()) - 5
    started(service, room, creation_time)
    session = open_session(room)
    livekit.room.list_rooms.return_value = live_room(
        json.dumps({"access_level": "public", "breakout": {"session_id": "s"}})
    )

    started(service, room, creation_time)

    session.refresh_from_db()
    assert session.is_active
    livekit.room.update_room_metadata.assert_not_awaited()


@mock.patch("core.services.room_management.RoomManagement.delete_room")
def test_handle_room_started_closes_a_deleted_room_split(
    mock_delete_room, livekit, service
):
    """A deleted room LiveKit brings back ends its split with the room."""
    room = RoomFactory()
    session = open_session(room)
    room.soft_delete()

    started(service, room)

    session.refresh_from_db()
    assert not session.is_active
    mock_delete_room.assert_called_once_with(str(room.id))
    livekit.room.update_room_metadata.assert_not_called()


@override_settings(ROOM_TELEPHONY_ENABLED=True)
@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
def test_handle_room_started_keeps_a_split_whose_key_stays(
    mock_ensure_dispatch_rule, livekit, service
):
    """A failed key removal keeps the session active, for a host's Close to retry,
    and still leaves the room its phone dial-in rule."""
    room = RoomFactory()
    session = open_session(room)
    livekit.room.update_room_metadata.side_effect = TimeoutError

    with pytest.raises(MediaServerError):
        started(service, room)

    session.refresh_from_db()
    assert session.is_active
    mock_ensure_dispatch_rule.assert_called_once()


@override_settings(ROOM_TELEPHONY_ENABLED=True)
@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
def test_handle_room_started_dispatch_rule_fails_still_closes_breakout(
    mock_ensure_dispatch_rule, livekit, service
):
    """A failed dial-in rule still ends the stale split."""
    mock_ensure_dispatch_rule.side_effect = SIPException("boom")
    room = RoomFactory()
    session = open_session(room)

    with pytest.raises(ActionFailedError):
        started(service, room)

    session.refresh_from_db()
    assert not session.is_active


@mock.patch.object(SIPManagement, "ensure_dispatch_rule")
def test_handle_room_started_without_a_split_calls_no_media_server(
    mock_ensure_dispatch_rule, livekit, service
):
    """An ordinary start costs no LiveKit call."""
    started(service, RoomFactory())

    livekit.room.list_rooms.assert_not_awaited()


@pytest.mark.parametrize("failing", ["sip", "lobby"])
@override_settings(ROOM_TELEPHONY_ENABLED=True)
@mock.patch.object(LobbyService, "clear_room_cache")
@mock.patch.object(SIPManagement, "delete_dispatch_rule")
def test_handle_room_finished_cleanup_fails_still_closes_breakout(
    mock_delete_dispatch_rule, mock_clear_cache, livekit, service, failing
):
    """A failed dispatch rule delete or lobby clear still closes the split."""
    if failing == "sip":
        mock_delete_dispatch_rule.side_effect = SIPException("boom")
    else:
        mock_clear_cache.side_effect = RuntimeError("boom")
    room = RoomFactory()
    session = open_session(room)

    with pytest.raises(ActionFailedError):
        finished(service, room)

    session.refresh_from_db()
    assert not session.is_active
