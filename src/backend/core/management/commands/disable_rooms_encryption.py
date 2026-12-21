"""Turn off the encryption of the rooms left encrypted."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.models import EncryptionMode, Room, User


class Command(BaseCommand):
    """
    Turn off the encryption of every room, once ENCRYPTION_ENABLED is off.

    Disabling encryption on a server leaves its encrypted rooms as they are:
    they still cannot be recorded, subtitled or dialed in to, until their
    owners or administrators turn their encryption off one by one.

    Only the database is updated. A meeting in progress keeps its encryption
    until it ends.
    """

    help = "Turn off the encryption of the rooms left encrypted"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Count what would be changed without changing it",
        )
        parser.add_argument(
            "--reset-user-defaults",
            action="store_true",
            help="Also reset the default room encryption mode of the users",
        )

    def handle(self, *args, **options):
        """Reset the encryption mode of the rooms, and of the users if asked."""

        if settings.ENCRYPTION_ENABLED:
            raise CommandError(
                "Encryption is enabled. Set ENCRYPTION_ENABLED to False first, "
                "so that rooms cannot be encrypted again."
            )

        # Soft-deleted rooms are hidden by `Room.objects`, hence `Room.all_objects`
        rooms = Room.all_objects.exclude(encryption_mode=EncryptionMode.NONE)
        users = User.objects.exclude(default_room_encryption_mode=EncryptionMode.NONE)

        if options["dry_run"]:
            self.stdout.write(
                f"[dry-run] {rooms.count()} room(s) would have their encryption "
                "turned off."
            )
            if options["reset_user_defaults"]:
                self.stdout.write(
                    f"[dry-run] {users.count()} user(s) would have their default "
                    "room encryption mode reset."
                )
            return

        room_count = rooms.update(encryption_mode=EncryptionMode.NONE)
        self.stdout.write(f"Turned off the encryption of {room_count} room(s).")

        if options["reset_user_defaults"]:
            user_count = users.update(default_room_encryption_mode=EncryptionMode.NONE)
            self.stdout.write(
                f"Reset the default room encryption mode of {user_count} user(s)."
            )
