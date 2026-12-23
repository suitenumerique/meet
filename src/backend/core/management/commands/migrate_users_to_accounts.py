"""Management command to migrate the users to LaSuite Accounts."""

import logging

from django.contrib.auth import get_user_model
from django.db import transaction

from lasuite.oidc_login.management.commands import migrate_users_to_accounts

from core.models import EncryptionMode
from core.services.user_merge import merge_users

User = get_user_model()
logger = logging.getLogger(__name__)


def _is_privileged(user):
    return user.is_staff or user.is_superuser


def _kept_and_stale(user, holder):
    """Return the user to keep, then the one to merge into it."""
    if _is_privileged(user) != _is_privileged(holder):
        return (user, holder) if _is_privileged(user) else (holder, user)

    if bool(user.email) != bool(holder.email):
        return (user, holder) if user.email else (holder, user)

    stale, kept = sorted(
        (user, holder), key=lambda candidate: (candidate.created_at, candidate.pk)
    )
    return kept, stale


class Command(migrate_users_to_accounts.Command):
    """
    Send the users to LaSuite Accounts by batches, then store their Accounts sub.

    The users without a sub, the staff users and the users already migrated are
    left out, as in django-lasuite, and so are the superusers, the deactivated users
    and the users without an email. A user whose Accounts sub is already held by
    another user is the same person: both users are merged into the staff or
    superuser one, else into the one with an email, else into the most recently
    created one.
    """

    help = __doc__

    def get_users_queryset(self):
        """
        Leave out the superusers and deactivated users, on top of the staff ones, and
        the users without an email: Accounts refuses them, so they would be sent by
        each run and could fill the batches of a cron.
        """
        return (
            super()
            .get_users_queryset()
            .filter(is_active=True, email__isnull=False)
            .exclude(email="")
            .exclude(is_superuser=True)
        )

    def handle_duplicate(self, user, holder):
        """
        Merge the user and the holder of its Accounts sub, and return whether the
        user is the one kept.

        A user that took its Accounts sub since the batch was read is its own
        holder: it is kept as it is. A merge that fails is rolled back alone and
        logged: both users are left as they were, for a next run.
        """
        if user.pk == holder.pk:
            return True

        try:
            with transaction.atomic():
                return self._merge(user, holder)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("User %s: merge with user %s failed", user.pk, holder.pk)
            return False

    @staticmethod
    def _merge(user, holder):
        locked = {
            candidate.pk: candidate
            for candidate in User.objects.select_for_update().filter(
                pk__in=(user.pk, holder.pk)
            )
        }
        current_user = locked.get(user.pk)
        current_holder = locked.get(holder.pk)

        if (
            current_user is None
            or current_holder is None
            or current_holder.sub != holder.sub
        ):
            logger.warning(
                "User %s: duplicate of user %s left for a next run",
                user.pk,
                holder.pk,
            )
            return False

        kept, stale = _kept_and_stale(current_user, current_holder)

        inherited = {}
        if kept.is_active and not stale.is_active:
            inherited["is_active"] = False
        if stale.is_device and not kept.is_device:
            inherited["is_device"] = True
        if stale.default_room_access_level and not kept.default_room_access_level:
            inherited["default_room_access_level"] = stale.default_room_access_level
        if stale.default_room_configuration and not kept.default_room_configuration:
            inherited["default_room_configuration"] = stale.default_room_configuration
        if (
            stale.default_room_encryption_mode != EncryptionMode.NONE
            and kept.default_room_encryption_mode == EncryptionMode.NONE
        ):
            inherited["default_room_encryption_mode"] = (
                stale.default_room_encryption_mode
            )
        if inherited:
            User.objects.filter(pk=kept.pk).update(**inherited)

        merge_users(stale, kept)
        logger.info("User %s merged into user %s", stale.pk, kept.pk)

        return kept.pk == user.pk
