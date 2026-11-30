"""Merge a user into another one."""

from core.models import File, RecordingAccess, ResourceAccess, RoleChoices, User

ROLE_PRIORITY = frozendict(
    {
        RoleChoices.OWNER: 3,
        RoleChoices.ADMIN: 2,
        RoleChoices.MEMBER: 1,
    }
)


def _merge_resource_accesses(stale_user, kept_user):
    """Transfer room memberships from stale_user to kept_user."""
    for ra in ResourceAccess.objects.filter(user=stale_user):
        existing = ResourceAccess.objects.filter(
            user=kept_user, resource=ra.resource
        ).first()

        if existing is None:
            ra.user = kept_user
            ra.save(update_fields=["user"])
        else:
            if ROLE_PRIORITY.get(ra.role, 0) > ROLE_PRIORITY.get(existing.role, 0):
                existing.role = ra.role
                existing.save(update_fields=["role"])
            ra.delete()


def _merge_recording_accesses(stale_user, kept_user):
    """Transfer recording accesses from stale_user to kept_user."""
    for rca in RecordingAccess.objects.filter(user=stale_user):
        existing = RecordingAccess.objects.filter(
            user=kept_user, recording=rca.recording
        ).first()

        if existing is None:
            rca.user = kept_user
            rca.save(update_fields=["user"])
        else:
            if ROLE_PRIORITY.get(rca.role, 0) > ROLE_PRIORITY.get(existing.role, 0):
                existing.role = rca.role
                existing.save(update_fields=["role"])
            rca.delete()


def _merge_files(stale_user, kept_user):
    """Re-assign files created by stale_user to kept_user."""
    File.objects.filter(creator=stale_user).update(creator=kept_user)


def merge_users(stale_user, kept_user):
    """
    Transfer the room memberships, recording accesses and files of stale_user to
    kept_user, then delete stale_user.

    When both users hold an access to the same room or recording, the
    higher-privilege role wins. The caller provides the transaction. The
    stale_user instance keeps its primary key.
    """
    _merge_resource_accesses(stale_user, kept_user)
    _merge_recording_accesses(stale_user, kept_user)
    _merge_files(stale_user, kept_user)
    User.objects.filter(pk=stale_user.pk).delete()
