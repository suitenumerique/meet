"""Room management service for LiveKit rooms."""

# pylint: disable=no-name-in-module

import contextlib
import json
from logging import getLogger
from typing import Dict, Optional

from django.conf import settings

from asgiref.sync import async_to_sync
from livekit.api import (
    DeleteRoomRequest,
    ListRoomsRequest,
    TwirpError,
    TwirpErrorCode,
    UpdateRoomMetadataRequest,
)

from core import utils
from core.models import Room

from .sip_management import SIPException, SIPManagement

logger = getLogger(__name__)


class RoomManagementException(Exception):
    """Exception raised when a room management operation fails."""


class RoomNotFoundException(RoomManagementException):
    """Raised when the target room does not exist in LiveKit."""


class RoomManagement:
    """Service for managing LiveKit rooms."""

    @classmethod
    @async_to_sync
    async def update_metadata(
        cls,
        room_name: str,
        metadata: Optional[Dict] = None,
        remove_keys: Optional[list[str]] = None,
    ):
        """Merge values into a LiveKit room's metadata.

        The `room_name` corresponds to the LiveKit room identifier
        (i.e. the Room model's UUID as a string).

        Raises:
            RoomNotFoundException: the room does not exist in LiveKit.
            RoomManagementException: the metadata update otherwise fails.
        """

        lkapi = utils.create_livekit_client()

        try:
            response = await lkapi.room.list_rooms(ListRoomsRequest(names=[room_name]))

            if not response.rooms:
                logger.warning(
                    "Room %s not found in LiveKit, skipping metadata update",
                    room_name,
                )
                raise RoomNotFoundException("Room does not exist")

            existing_metadata = json.loads(response.rooms[0].metadata or "{}")

            for key in remove_keys or []:
                existing_metadata.pop(key, None)

            updated_metadata = {**existing_metadata, **(metadata or {})}

            await lkapi.room.update_room_metadata(
                UpdateRoomMetadataRequest(
                    room=room_name,
                    metadata=json.dumps(updated_metadata),
                )
            )

        except (TwirpError, TimeoutError) as e:
            if isinstance(e, TwirpError) and e.code == TwirpErrorCode.NOT_FOUND:
                raise RoomNotFoundException("Room does not exist") from e

            logger.exception(
                "Unexpected error updating metadata for room %s",
                room_name,
            )
            raise RoomManagementException("Could not update room metadata") from e

        finally:
            await lkapi.aclose()

    @classmethod
    @async_to_sync
    async def delete_room(cls, room_name: str):
        """Delete a LiveKit room and disconnect all participants.

        Raises:
            RoomNotFoundException: the room does not exist in LiveKit.
            RoomManagementException: the deletion otherwise fails.
        """

        lkapi = utils.create_livekit_client()

        try:
            await lkapi.room.delete_room(DeleteRoomRequest(room=room_name))
            logger.info("Deleted LiveKit room %s", room_name)
        except (TwirpError, TimeoutError) as e:
            if isinstance(e, TwirpError) and e.code == TwirpErrorCode.NOT_FOUND:
                logger.warning(
                    "Room %s not found in LiveKit, skipping deletion",
                    room_name,
                )
                raise RoomNotFoundException("Room does not exist") from e

            logger.exception("Unexpected error deleting room %s", room_name)
            raise RoomManagementException("Could not delete room") from e
        finally:
            await lkapi.aclose()

    @classmethod
    def soft_delete(cls, room: Room):
        """Soft delete a room, remove its SIP routing and close its LiveKit room."""

        room.soft_delete()
        rule_deleted = False

        try:
            rule_deleted = cls._delete_dispatch_rule(room)

            with contextlib.suppress(RoomNotFoundException):
                cls.delete_room(str(room.id))
        except Exception:
            Room.all_objects.filter(pk=room.pk, deleted_at=room.deleted_at).update(
                deleted_at=None
            )
            room.deleted_at = None
            if rule_deleted:
                cls._restore_dispatch_rule(room)
            raise

    @staticmethod
    def _delete_dispatch_rule(room: Room):
        """Delete a room's SIP dispatch rule, so its PIN no longer routes calls.

        This cannot be left to the room_finished webhook: a roomkit join creates
        the rule before any LiveKit room exists, so no room may ever finish.

        Returns whether a rule was deleted
        """

        if not (settings.ROOM_TELEPHONY_ENABLED or settings.ROOMKIT_ENABLED):
            return False

        try:
            return SIPManagement().delete_dispatch_rule(room.id)
        except SIPException as e:
            raise RoomManagementException("Could not delete dispatch rule") from e

    @staticmethod
    def _restore_dispatch_rule(room: Room):
        """Recreate a room's SIP dispatch rule after a failed soft delete."""

        try:
            SIPManagement().ensure_dispatch_rule(room)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Could not restore dispatch rule for room %s", room.id)

    @classmethod
    @async_to_sync
    async def list_live_room_names(cls):
        """Name every room LiveKit holds right now, in one request.

        Raises:
            RoomManagementException: the listing fails.
        """

        lkapi = utils.create_livekit_client()

        try:
            response = await lkapi.room.list_rooms(ListRoomsRequest())
        except (TwirpError, TimeoutError) as e:
            logger.exception("Unexpected error listing LiveKit rooms")
            raise RoomManagementException("Could not list rooms") from e
        finally:
            await lkapi.aclose()

        return {room.name for room in response.rooms}

    @classmethod
    def sync_room_metadata(cls, room):
        """Push a room's configuration, access level and encryption mode to its
        LiveKit room metadata.

        Failures are swallowed: a room that is not live yet, or a LiveKit hiccup,
        should never fail the request that triggered the update.

        Returns whether the metadata of a live room was updated.
        """

        metadata = {
            "configuration": room.configuration,
            "access_level": room.effective_access_level,
            "encryption_mode": room.encryption_mode,
        }

        try:
            cls.update_metadata(
                room_name=str(room.id),
                metadata=metadata,
            )
        except RoomNotFoundException:
            logger.info(
                "LiveKit room %s does not exist yet, skipping metadata sync",
                room.id,
            )
            return False
        except RoomManagementException:
            logger.warning(
                "Failed to sync metadata to LiveKit for room %s",
                room.id,
            )
            return False

        return True

    @classmethod
    def sync_dispatch_rule(cls, room, is_live):
        """Align a room's SIP dispatch rule with whether SIP devices can join it.

        The rule is deleted when they no longer can. A live room gets it back
        when they can again: it is otherwise only created when the room starts.

        Failures are swallowed, as for the metadata.
        """

        try:
            if not room.is_sip_available:
                cls._delete_dispatch_rule(room)
            elif is_live:
                SIPManagement().ensure_dispatch_rule(room)
        except (SIPException, RoomManagementException):
            logger.error("Failed to sync the dispatch rule of room %s", room.id)
