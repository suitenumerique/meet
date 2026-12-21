"""
A webhook closing the split, raced against an open or a move, leaves no key live
for a closed session.
"""

# pylint: disable=W0621,W0613,W0212
import json
import threading
import time
from unittest import mock

from django.db import connection

import pytest

from core import models
from core.breakout import services
from core.factories import RoomFactory, UserFactory

pytestmark = pytest.mark.django_db(transaction=True)


def live_metadata(livekit):
    """The meeting's metadata as the fake media server holds it now."""
    return json.loads(livekit.room.list_rooms.return_value.rooms[0].metadata)


def run_closing(target, *args, **kwargs):
    """Run on a thread with its own connection, closed at the end."""
    try:
        target(*args, **kwargs)
    finally:
        connection.close()


def test_webhook_close_between_open_commit_and_write(livekit):
    """A close landing after open's commit and before its write takes the key off."""
    room = RoomFactory()
    real_write = services._write_metadata
    closers = []

    def racing_write(room_id, **changes):
        if "metadata" in changes and not closers:
            closer = threading.Thread(
                target=run_closing,
                args=(services.close_active_sessions, room.id),
                kwargs={"clear_metadata": True},
            )
            closers.append(closer)
            closer.start()
            closer.join(timeout=2)
        return real_write(room_id, **changes)

    with (
        mock.patch.object(services, "_write_metadata", new=racing_write),
        pytest.raises(services.SessionClosed),
    ):
        services.open_session(
            room,
            UserFactory(),
            [
                {"name": "Room 1", "participants": [{"identity": "alice"}]},
                {"name": "Room 2", "participants": [{"identity": "bob"}]},
            ],
        )
    closers[0].join(timeout=10)

    session = models.BreakoutSession.objects.get()
    assert not session.is_active
    assert "breakout" not in live_metadata(livekit)


def test_webhook_close_waits_for_a_move(livekit):
    """A close arriving while a move holds the row runs after it, so the key goes."""
    room = RoomFactory()
    session = models.BreakoutSession.objects.create(room=room)
    for position in range(2):
        models.BreakoutRoom.objects.create(
            session=session, name=f"Room {position + 1}", position=position
        )
    paused, release = threading.Event(), threading.Event()
    real_write = services._write_metadata

    def pausing_write(room_id, **changes):
        # The move has passed its active check: hold it before its write.
        if "metadata" in changes and threading.current_thread().name == "move":
            paused.set()
            release.wait(timeout=10)
        return real_write(room_id, **changes)

    with mock.patch.object(services, "_write_metadata", new=pausing_write):
        move = threading.Thread(
            name="move",
            target=run_closing,
            args=(services.move_participant, session, "alice", 1),
        )
        move.start()
        assert paused.wait(timeout=10)
        close = threading.Thread(
            target=run_closing,
            args=(services.close_active_sessions, room.id),
            kwargs={"clear_metadata": True},
        )
        close.start()
        time.sleep(0.5)
        release.set()
        move.join(timeout=15)
        close.join(timeout=15)

    session.refresh_from_db()
    assert not session.is_active
    assert "breakout" not in live_metadata(livekit)


ROOMS = [
    {"name": "Room 1", "participants": [{"identity": "alice"}]},
    {"name": "Room 2", "participants": [{"identity": "bob"}]},
]


def test_open_whose_cleanup_fails_goes_active_again(livekit):
    """A failed removal after a racing close keeps the split active, so a close retries."""
    room = RoomFactory()
    real_write = services._write_metadata
    closers = []

    def racing_write(room_id, **changes):
        if threading.current_thread().name == "closer":
            return real_write(room_id, **changes)
        if "metadata" in changes and not closers:
            closer = threading.Thread(
                name="closer",
                target=run_closing,
                args=(services.close_active_sessions, room.id),
                kwargs={"clear_metadata": True},
            )
            closers.append(closer)
            closer.start()
            closer.join(timeout=2)
        elif "remove_keys" in changes:
            raise services.MediaServerError()
        return real_write(room_id, **changes)

    with (
        mock.patch.object(services, "_write_metadata", new=racing_write),
        pytest.raises(services.MediaServerError),
    ):
        services.open_session(room, UserFactory(), ROOMS)
    closers[0].join(timeout=10)

    session = models.BreakoutSession.objects.get()
    assert session.is_active
    assert "breakout" in live_metadata(livekit)
    services.close_active_sessions(room.id, clear_metadata=True)
    assert "breakout" not in live_metadata(livekit)


def test_open_overtaken_by_a_newer_split_writes_the_newer_key(livekit):
    """An open closed mid-write leaves the key to the split opened since."""
    room = RoomFactory()
    real_write = services._write_metadata
    racers = []

    def racing_write(room_id, **changes):
        if threading.current_thread().name != "racer" and (
            "metadata" in changes and not racers
        ):
            close = threading.Thread(
                name="racer",
                target=run_closing,
                args=(services.close_active_sessions, room.id),
                kwargs={"clear_metadata": True},
            )
            newer = threading.Thread(
                name="racer",
                target=run_closing,
                args=(services.open_session, room, UserFactory(), ROOMS[::-1]),
            )
            racers.extend([close, newer])
            for racer in racers:
                racer.start()
                racer.join(timeout=5)
        return real_write(room_id, **changes)

    with (
        mock.patch.object(services, "_write_metadata", new=racing_write),
        pytest.raises(services.SessionAlreadyActive),
    ):
        services.open_session(room, UserFactory(), ROOMS)

    newer = models.BreakoutSession.objects.get(is_active=True)
    assert models.BreakoutSession.objects.filter(is_active=False).count() == 1
    assert live_metadata(livekit)["breakout"]["session_id"] == str(newer.id)


def test_open_overtaken_retries_a_failed_rewrite_of_the_newer_key(livekit):
    """A rewrite of the newer split's key that fails once is tried again."""
    room = RoomFactory()
    real_write = services._write_metadata
    racers = []
    main_writes = []

    def racing_write(room_id, **changes):
        if threading.current_thread().name == "racer":
            return real_write(room_id, **changes)
        if "metadata" in changes:
            main_writes.append(changes)
        if len(main_writes) == 1 and not racers:
            close = threading.Thread(
                name="racer",
                target=run_closing,
                args=(services.close_active_sessions, room.id),
                kwargs={"clear_metadata": True},
            )
            newer = threading.Thread(
                name="racer",
                target=run_closing,
                args=(services.open_session, room, UserFactory(), ROOMS[::-1]),
            )
            racers.extend([close, newer])
            for racer in racers:
                racer.start()
                racer.join(timeout=5)
        elif len(main_writes) == 2:
            raise services.MediaServerError()
        return real_write(room_id, **changes)

    with (
        mock.patch.object(services, "_write_metadata", new=racing_write),
        pytest.raises(services.SessionAlreadyActive),
    ):
        services.open_session(room, UserFactory(), ROOMS)

    newer = models.BreakoutSession.objects.get(is_active=True)
    assert len(main_writes) == 3
    assert live_metadata(livekit)["breakout"]["session_id"] == str(newer.id)


def test_open_overtaken_gives_up_when_both_rewrites_fail(livekit, caplog):
    """A rewrite of the newer split's key that fails twice is logged and raised."""
    room = RoomFactory()
    real_write = services._write_metadata
    racers = []
    main_writes = []

    def racing_write(room_id, **changes):
        if threading.current_thread().name == "racer":
            return real_write(room_id, **changes)
        if "metadata" in changes:
            main_writes.append(changes)
        if len(main_writes) == 1 and not racers:
            close = threading.Thread(
                name="racer",
                target=run_closing,
                args=(services.close_active_sessions, room.id),
                kwargs={"clear_metadata": True},
            )
            newer = threading.Thread(
                name="racer",
                target=run_closing,
                args=(services.open_session, room, UserFactory(), ROOMS[::-1]),
            )
            racers.extend([close, newer])
            for racer in racers:
                racer.start()
                racer.join(timeout=5)
        elif len(main_writes) > 1:
            raise services.MediaServerError()
        return real_write(room_id, **changes)

    with (
        mock.patch.object(services, "_write_metadata", new=racing_write),
        pytest.raises(services.MediaServerError),
    ):
        services.open_session(room, UserFactory(), ROOMS)

    assert len(main_writes) == 3
    assert "may name closed split" in caplog.text
    models.BreakoutSession.objects.get(is_active=True)


def test_open_taking_back_a_late_write_keeps_a_newer_splits_key(livekit):
    """An open whose write landed over a newer split's key, then failed, gives it back."""
    room = RoomFactory()
    real_write = services._write_metadata
    racers = []

    def racing_write(room_id, **changes):
        if threading.current_thread().name == "racer":
            return real_write(room_id, **changes)
        if "metadata" in changes and not racers:
            close = threading.Thread(
                name="racer",
                target=run_closing,
                args=(services.close_active_sessions, room.id),
                kwargs={"clear_metadata": True},
            )
            newer = threading.Thread(
                name="racer",
                target=run_closing,
                args=(services.open_session, room, UserFactory(), ROOMS[::-1]),
            )
            racers.extend([close, newer])
            for racer in racers:
                racer.start()
                racer.join(timeout=5)
            # The open's write lands, then answers past its deadline.
            real_write(room_id, **changes)
            raise services.MediaServerError()
        return real_write(room_id, **changes)

    with (
        mock.patch.object(services, "_write_metadata", new=racing_write),
        pytest.raises(services.MediaServerError),
    ):
        services.open_session(room, UserFactory(), ROOMS)

    newer = models.BreakoutSession.objects.get()
    assert newer.is_active
    assert live_metadata(livekit)["breakout"]["session_id"] == str(newer.id)


def test_open_taking_back_a_late_write_waits_for_a_move(livekit):
    """An open whose write timed out yet landed takes the key back after a racing move."""
    room = RoomFactory()
    real_write = services._write_metadata
    paused, release = threading.Event(), threading.Event()
    movers = []

    def racing_write(room_id, **changes):
        if threading.current_thread().name == "move":
            # The move holds the row: hold it before its write.
            paused.set()
            release.wait(timeout=10)
            return real_write(room_id, **changes)
        if "metadata" in changes and not movers:
            # The open's write lands, then answers past its deadline.
            real_write(room_id, **changes)
            session = models.BreakoutSession.objects.get()
            mover = threading.Thread(
                name="move",
                target=run_closing,
                args=(services.move_participant, session, "alice", 1),
            )
            movers.append(mover)
            mover.start()
            assert paused.wait(timeout=10)
            threading.Timer(0.5, release.set).start()
            raise services.MediaServerError()
        return real_write(room_id, **changes)

    with (
        mock.patch.object(services, "_write_metadata", new=racing_write),
        pytest.raises(services.MediaServerError),
    ):
        services.open_session(room, UserFactory(), ROOMS)
    movers[0].join(timeout=15)

    assert not models.BreakoutSession.objects.exists()
    assert "breakout" not in live_metadata(livekit)
