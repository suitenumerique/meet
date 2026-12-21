"""Open and close breakout sessions, and announce them in the meeting's metadata."""

import contextlib
from logging import getLogger

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from rest_framework import exceptions

from core import models
from core.breakout.serializers import MAX_PARTICIPANTS
from core.recording.worker.exceptions import RecordingStopError
from core.recording.worker.factories import get_worker_service
from core.recording.worker.mediator import WorkerServiceMediator
from core.services.room_management import (
    MetadataWriteTimeout,
    RoomManagement,
    RoomManagementException,
    RoomNotFoundException,
)

logger = getLogger(__name__)

METADATA_KEY = "breakout"


class SessionAlreadyActive(exceptions.APIException):
    """The meeting already has an active breakout session."""

    status_code = 409
    default_detail = _("This meeting already has an active breakout session.")


class RecordingInProgress(exceptions.APIException):
    """A recording would capture every breakout room, so the two never overlap."""

    status_code = 409
    default_detail = _("Stop the recording before opening breakout rooms.")


class SessionClosed(exceptions.APIException):
    """The breakout session has closed, so nobody moves in it."""

    status_code = 409
    default_detail = _("These breakout rooms are closed.")


class MediaServerError(exceptions.APIException):
    """A media server call failed; the detail never carries the upstream error."""

    status_code = 503
    default_detail = _("The media server could not be reached. Try again.")


def active_sessions(room_id):
    """The meeting's active breakout session, as a queryset of zero or one."""
    return models.BreakoutSession.objects.filter(room_id=room_id, is_active=True)


def has_active_session(room):
    """True while the meeting is split into breakout rooms."""
    return active_sessions(room.id).exists()


def close_active_sessions(room_id, clear_metadata=False, opened_before=None):
    """Close the meeting's split; clear_metadata also takes its key off a live room.

    With opened_before, a split opened since then stays open.
    """
    # Under the meeting's row lock, deleted room included, so a move cannot
    # write the split back after this, and an open checking its session after
    # its write sees this close.
    with transaction.atomic():
        models.Room.all_objects.select_for_update().filter(pk=room_id).first()
        sessions = active_sessions(room_id)
        if opened_before is not None:
            sessions = sessions.filter(created_at__lt=opened_before)
        # LiveKit reloads a room with its metadata, so every browser would stay split.
        # A failed removal keeps the session active, so a host's Close tries again.
        if clear_metadata and sessions.exists():
            _write_metadata(room_id, remove_keys=[METADATA_KEY])
        sessions.update(is_active=False, updated_at=timezone.now())


def lock_room_row(room):
    """Hold the meeting's row until the transaction ends.

    Opening, moving, closing and starting a recording all take it, so none slips
    past another's check.
    """
    models.Room.all_objects.select_for_update().filter(pk=room.pk).first()


def _split_metadata(session):
    """The metadata every browser reads, as the session's rows hold it.

    For two rooms, alice in the first and bob in the second:
    {"session_id": "<uuid>", "rooms": ["Room 1", "Room 2"],
     "assignments": {"alice": 0, "bob": 1}}
    """
    return {
        "session_id": str(session.id),
        "rooms": [room.name for room in session.rooms.order_by("position")],
        "assignments": dict(
            session.assignments.values_list("identity", "breakout_room__position")
        ),
    }


def _write_metadata(room_id, **changes):
    """Change the meeting's metadata through its one writer; False when it is not live."""
    try:
        RoomManagement.update_metadata(str(room_id), **changes)
    except RoomNotFoundException:
        return False
    except Exception as error:
        logger.exception("Breakout metadata write to room %s failed", room_id)
        raise MediaServerError() from error
    return True


def _recorder_running(room_id):
    """True while the media server records the meeting, whatever its rows say."""
    try:
        return RoomManagement.has_active_egress(str(room_id))
    except RoomManagementException as error:
        raise MediaServerError() from error


def _stop_recordings(room):
    """Stop the meeting's active recordings, for a host who opens rooms over one."""
    for recording in room.recordings.filter(
        status=models.RecordingStatusChoices.ACTIVE
    ):
        mediator = WorkerServiceMediator(get_worker_service(mode=recording.mode))
        try:
            mediator.stop(recording)
        except RecordingStopError as error:
            raise MediaServerError() from error


def _take_back(room, session):
    """Undo a first write that failed, which may still have landed.

    Should the undo fail too, the session stays active, so a close retries. The
    row lock keeps a move from writing the split back before the delete, and a
    split opened since gets its own key back, since the write may have landed
    over it.
    """
    with contextlib.suppress(MediaServerError), transaction.atomic():
        lock_room_row(room)
        current = active_sessions(room.id).exclude(pk=session.pk).first()
        if current is not None:
            _write_metadata(room.id, metadata={METADATA_KEY: _split_metadata(current)})
        else:
            _write_metadata(room.id, remove_keys=[METADATA_KEY])
        session.delete()


def _rewrite_split(room, current, closed):
    """Write the current split's key, trying twice, over the closed one's."""
    split = {METADATA_KEY: _split_metadata(current)}
    try:
        _write_metadata(room.id, metadata=split)
    except MediaServerError:
        try:
            _write_metadata(room.id, metadata=split)
        except MediaServerError:
            logger.warning(
                "Breakout key of room %s may name closed split %s", room.id, closed.id
            )
            raise


def open_session(room, user, rooms, stop_recording=False):
    """Write the session and its assignments, then announce them to the meeting.

    1. With stop_recording, stop the active recording: the host was warned.
    2. Refuse while a recorder runs, or a recording starts.
    3. Under the meeting's row lock, store the session, its rooms and who goes where.
    4. Write the split into the LiveKit room's metadata, which every browser reads.
       A refused write deletes the session again. An unanswered one may still
       land, so the session stays active for the panel to list and a Close to
       remove whatever landed.
    """
    if stop_recording:
        _stop_recordings(room)
    # A recorder whose stop failed still runs with no active recording row.
    if _recorder_running(room.id):
        raise RecordingInProgress()
    try:
        with transaction.atomic():
            lock_room_row(room)
            if has_active_session(room):
                raise SessionAlreadyActive()
            if room.recordings.filter(
                status__in=[
                    models.RecordingStatusChoices.ACTIVE,
                    models.RecordingStatusChoices.INITIATED,
                ]
            ).exists():
                raise RecordingInProgress()
            session = models.BreakoutSession.objects.create(room=room, created_by=user)
            breakout_rooms = models.BreakoutRoom.objects.bulk_create(
                models.BreakoutRoom(
                    session=session, name=data["name"], position=position
                )
                for position, data in enumerate(rooms)
            )
            models.BreakoutAssignment.objects.bulk_create(
                models.BreakoutAssignment(
                    session=session,
                    breakout_room=breakout_room,
                    identity=participant["identity"],
                )
                for data, breakout_room in zip(rooms, breakout_rooms, strict=True)
                for participant in data["participants"]
            )
    except IntegrityError as error:
        raise SessionAlreadyActive() from error

    try:
        is_live = _write_metadata(
            room.id, metadata={METADATA_KEY: _split_metadata(session)}
        )
    except MediaServerError as error:
        if not isinstance(error.__cause__, MetadataWriteTimeout):
            _take_back(room, session)
        raise
    # No LiveKit room: nobody is in the meeting to split.
    if not is_live:
        session.delete()
        raise MediaServerError()
    # A close between the commit and the write found no key; take it off now.
    # Should that fail, the session goes active again, its key maybe gone
    # already, so a Close repairs it.
    with transaction.atomic():
        lock_room_row(room)
        session.refresh_from_db(fields=["is_active"])
        if session.is_active:
            return session
        current = active_sessions(room.id).first()
        if current is not None:
            # A split opened since may have written before this one landed.
            _rewrite_split(room, current, closed=session)
            # The caller's split never opened: its browser refetches the current one.
            raise SessionAlreadyActive()
        try:
            _write_metadata(room.id, remove_keys=[METADATA_KEY])
        except MediaServerError:
            session.is_active = True
            session.save(update_fields=["is_active", "updated_at"])
        else:
            raise SessionClosed()
    raise MediaServerError()


def move_participant(session, identity, position):
    """Send one participant to the room at position, or to the main room on None."""
    with transaction.atomic():
        lock_room_row(session.room)
        if not active_sessions(session.room_id).filter(pk=session.pk).exists():
            raise SessionClosed()
        if position is None:
            session.assignments.filter(identity=identity).delete()
        else:
            try:
                breakout_room = session.rooms.get(position=position)
            except models.BreakoutRoom.DoesNotExist as error:
                raise exceptions.ValidationError(
                    {"room": _("This room does not exist.")}
                ) from error
            # The cap an open checks holds for a split grown one move at a time.
            assignments = session.assignments.exclude(identity=identity)
            if assignments.count() >= MAX_PARTICIPANTS:
                raise exceptions.ValidationError(
                    {
                        "identity": _("A split holds at most %(max)d participants.")
                        % {"max": MAX_PARTICIPANTS}
                    }
                )
            models.BreakoutAssignment.objects.update_or_create(
                session=session,
                identity=identity,
                defaults={"breakout_room": breakout_room},
            )
        # A failed write rolls the rows back; one that lands after its deadline
        # is written over by the next move or close.
        if not _write_metadata(
            session.room_id, metadata={METADATA_KEY: _split_metadata(session)}
        ):
            raise MediaServerError()
    return session


def close_session(session):
    """Remove the split from the metadata, then mark the session closed.

    Closing a closed session does nothing. A close whose metadata removal fails
    leaves the session active, so closing it again tries again.
    """
    # The row lock a move holds keeps it from writing the split back after this.
    with transaction.atomic():
        lock_room_row(session.room)
        session.refresh_from_db(fields=["is_active"])
        if not session.is_active:
            return session
        _write_metadata(session.room_id, remove_keys=[METADATA_KEY])
        session.is_active = False
        session.save(update_fields=["is_active", "updated_at"])
    return session
