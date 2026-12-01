"""Tests for the disable_rooms_encryption management command."""

from io import StringIO

from django.core.management import CommandError, call_command
from django.utils import timezone

import pytest

from core import factories, models

pytestmark = pytest.mark.django_db


@pytest.fixture(name="encryption_disabled", autouse=True)
def fixture_encryption_disabled(settings):
    """Run the command on a server that stopped offering encryption."""
    settings.ENCRYPTION_ENABLED = False


def call_disable(*args):
    """Run the command and return what it wrote on stdout."""
    out = StringIO()
    call_command("disable_rooms_encryption", *args, stdout=out)
    return out.getvalue()


def encryption_mode(room):
    """Return the encryption mode the room has in database, soft deleted or not."""
    return models.Room.all_objects.get(pk=room.pk).encryption_mode


def test_disable_rooms_encryption_refused_while_enabled(settings):
    """Should refuse to run while rooms can still be encrypted."""
    settings.ENCRYPTION_ENABLED = True
    room = factories.RoomFactory(encryption_mode="basic")

    with pytest.raises(CommandError, match="Encryption is enabled"):
        call_disable()

    assert encryption_mode(room) == "basic"


def test_disable_rooms_encryption_turns_off_encrypted_rooms():
    """Should turn off the encryption of every room, soft deleted or not, and
    leave the default of the users alone."""
    encrypted_room = factories.RoomFactory(encryption_mode="basic")
    deleted_room = factories.RoomFactory(
        encryption_mode="basic", deleted_at=timezone.now()
    )
    plain_room = factories.RoomFactory()
    user = factories.UserFactory(default_room_encryption_mode="basic")

    assert call_disable() == "Turned off the encryption of 2 room(s).\n"

    assert encryption_mode(encrypted_room) == "none"
    assert encryption_mode(deleted_room) == "none"
    assert encryption_mode(plain_room) == "none"
    user.refresh_from_db()
    assert user.default_room_encryption_mode == "basic"


def test_disable_rooms_encryption_reset_user_defaults():
    """Should also reset the default encryption mode of the users when asked."""
    room = factories.RoomFactory(encryption_mode="basic")
    user = factories.UserFactory(default_room_encryption_mode="basic")
    other_user = factories.UserFactory()

    assert call_disable("--reset-user-defaults") == (
        "Turned off the encryption of 1 room(s).\n"
        "Reset the default room encryption mode of 1 user(s).\n"
    )

    assert encryption_mode(room) == "none"
    user.refresh_from_db()
    assert user.default_room_encryption_mode == "none"
    other_user.refresh_from_db()
    assert other_user.default_room_encryption_mode == "none"


def test_disable_rooms_encryption_dry_run():
    """Should count what would be changed without changing it on a dry run."""
    room = factories.RoomFactory(encryption_mode="basic")
    user = factories.UserFactory(default_room_encryption_mode="basic")

    assert call_disable("--dry-run") == (
        "[dry-run] 1 room(s) would have their encryption turned off.\n"
    )
    assert call_disable("--dry-run", "--reset-user-defaults") == (
        "[dry-run] 1 room(s) would have their encryption turned off.\n"
        "[dry-run] 1 user(s) would have their default room encryption mode reset.\n"
    )

    assert encryption_mode(room) == "basic"
    user.refresh_from_db()
    assert user.default_room_encryption_mode == "basic"
