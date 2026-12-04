"""Links to the web apps a meeting can open, filled per meeting."""

import base64
import json

from django.conf import settings
from django.utils.crypto import salted_hmac

from core.services.room_management import RoomManagement


def derive_secret(
    purpose: str, app_id: str, room_name: str, room_sid: str, size: int
) -> str:
    """Return `size` bytes of an HMAC keyed on SECRET_KEY, base64url without padding.

    The HMAC covers the app id, room name and room sid; `purpose` salts it, so the
    {room} and {key} secrets of one meeting differ.
    """
    message = json.dumps([app_id, room_name, room_sid])
    digest = salted_hmac(
        f"core.services.apps.{purpose}", message, algorithm="sha256"
    ).digest()
    return base64.urlsafe_b64encode(digest[:size]).rstrip(b"=").decode()


def build_link(app_id: str, room_name: str) -> str:
    """Return the app's link for the meeting now running in the room.

    Raises:
        RoomNotFoundException: no meeting is running in the room.
        RoomManagementException: LiveKit could not be asked.
    """
    room_sid = RoomManagement.get_live_room_sid(room_name)
    room_secret = derive_secret("room", app_id, room_name, room_sid, size=20)
    key_secret = derive_secret("key", app_id, room_name, room_sid, size=16)
    pattern = settings.APPS[app_id]["url"]
    return pattern.replace("{room}", room_secret).replace("{key}", key_secret)
