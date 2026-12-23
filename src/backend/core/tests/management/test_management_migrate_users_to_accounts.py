"""Tests for the migrate_users_to_accounts management command."""

import json
import logging
import uuid
from datetime import timedelta
from unittest import mock

from django.core.management import base, call_command
from django.utils import timezone

import pytest
import responses

from core.factories import (
    FileFactory,
    RecordingFactory,
    RoomFactory,
    UserFactory,
    UserRecordingAccessFactory,
    UserResourceAccessFactory,
)
from core.models import RecordingAccess, ResourceAccess, RoleChoices, User

pytestmark = pytest.mark.django_db

ISSUER = "https://accounts.example.com/api/v1.0/o"
ENDPOINT = "https://accounts.example.com/api/v1.0/users/import/"


@pytest.fixture(autouse=True)
def accounts_settings(settings):
    """Point the command to a fake LaSuite Accounts."""
    settings.OIDC_OP_URL = ISSUER
    settings.OIDC_OP_USERS_IMPORT_ENDPOINT = ENDPOINT
    settings.OIDC_RP_CLIENT_ID = "meet"
    settings.OIDC_RP_CLIENT_SECRET = "meet-secret"


def _user(days_old, **kwargs):
    """Create a user as if it was created `days_old` days ago."""
    user = UserFactory(**kwargs)
    User.objects.filter(pk=user.pk).update(
        created_at=timezone.now() - timedelta(days=days_old)
    )
    user.refresh_from_db()
    return user


def _mock_accounts(accounts_subs, statuses=None):
    """Answer each batch with the Accounts sub of its users, by current sub.

    A user without Accounts sub is reported with its status of `statuses`, invalid
    by default.
    """
    statuses = statuses or {}

    def answer(request):
        results = [
            {
                "pk": user["pk"],
                "status": statuses.get(
                    user["sub"],
                    "identity_provider" if user["sub"] in accounts_subs else "invalid",
                ),
                "accounts_sub": accounts_subs.get(user["sub"]),
            }
            for user in json.loads(request.body)["users"]
        ]
        return 200, {}, json.dumps({"results": results})

    responses.add_callback(
        responses.POST, ENDPOINT, callback=answer, content_type="application/json"
    )


def _sent_users(call_index=0):
    return json.loads(responses.calls[call_index].request.body)["users"]


@responses.activate
def test_migrate_stores_the_accounts_sub_and_issuer():
    """A user should get its Accounts sub and the issuer of Accounts."""
    user = UserFactory(sub="idp-sub", email="user@example.com", issuer=None)
    _mock_accounts({"idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts")

    user.refresh_from_db()
    assert user.sub == "accounts-sub"
    assert user.issuer == ISSUER

    request = responses.calls[0].request
    assert request.headers["Authorization"].startswith("Basic ")
    assert json.loads(request.body) == {
        "users": [{"pk": str(user.pk), "sub": "idp-sub", "email": "user@example.com"}],
        "dry_run": False,
    }


@responses.activate
def test_migrate_confirms_a_user_already_holding_its_accounts_sub():
    """A user created from a token, holding its Accounts sub without issuer, should
    only get the issuer."""
    user = UserFactory(sub="accounts-sub", issuer=None)
    _mock_accounts({"accounts-sub": "accounts-sub"}, {"accounts-sub": "accounts"})

    call_command("migrate_users_to_accounts")

    user.refresh_from_db()
    assert user.sub == "accounts-sub"
    assert user.issuer == ISSUER


@responses.activate
def test_migrate_only_sends_active_users_to_migrate():
    """Staff, superuser, deactivated, pending and already migrated users should not
    be sent."""
    user = UserFactory(sub="idp-sub")
    UserFactory(sub="staff-sub", is_staff=True)
    UserFactory(sub="superuser-sub", is_superuser=True)
    UserFactory(sub=None, is_staff=True, is_superuser=True)
    UserFactory(sub="inactive-sub", is_active=False)
    UserFactory(sub=None)
    UserFactory(sub="migrated-sub", issuer=ISSUER)
    _mock_accounts({"idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts")

    assert len(responses.calls) == 1
    assert [sent["pk"] for sent in _sent_users()] == [str(user.pk)]
    assert set(User.objects.exclude(pk=user.pk).values_list("sub", flat=True)) == {
        "staff-sub",
        "superuser-sub",
        "inactive-sub",
        None,
        "migrated-sub",
    }


@responses.activate
@pytest.mark.parametrize("email", [None, ""])
def test_migrate_users_without_email_do_not_fill_the_batches(email):
    """Users without an email, which Accounts refuses, should not be sent: each run
    of a cron would send the same ones and never reach the users behind them."""
    no_email = _user(10, sub="no-email-sub")
    User.objects.filter(pk=no_email.pk).update(email=email)
    user = _user(1, sub="idp-sub")
    _mock_accounts({"idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts", batch_size=1, max_batches=1)

    assert [sent["pk"] for sent in _sent_users()] == [str(user.pk)]
    user.refresh_from_db()
    assert (user.sub, user.issuer) == ("accounts-sub", ISSUER)
    no_email.refresh_from_db()
    assert (no_email.sub, no_email.issuer) == ("no-email-sub", None)


@responses.activate
def test_migrate_unmatched_users_are_left_unchanged(caplog):
    """A user Accounts cannot match should be logged and left as it is."""
    conflict = UserFactory(sub="conflict-sub")
    invalid = UserFactory(sub="invalid-sub")
    _mock_accounts({}, {"conflict-sub": "email_conflict"})

    with caplog.at_level(logging.WARNING):
        call_command("migrate_users_to_accounts")

    conflict.refresh_from_db()
    invalid.refresh_from_db()
    assert (conflict.sub, conflict.issuer) == ("conflict-sub", None)
    assert (invalid.sub, invalid.issuer) == ("invalid-sub", None)
    assert f"User {conflict.pk}: email_conflict" in caplog.text
    assert f"User {invalid.pk}: invalid" in caplog.text


@responses.activate
def test_migrate_stalled_queue_fails():
    """A run of a cron which migrates nobody while other users wait should fail."""
    UserFactory(sub="invalid-sub")
    UserFactory(sub="idp-sub")
    _mock_accounts({"idp-sub": "accounts-sub"})

    with pytest.raises(base.CommandError, match="No user was migrated"):
        call_command("migrate_users_to_accounts", batch_size=1, max_batches=1)


def test_migrate_requires_the_import_endpoint(settings):
    """The command should fail without OIDC_OP_USERS_IMPORT_ENDPOINT."""
    settings.OIDC_OP_USERS_IMPORT_ENDPOINT = None

    with pytest.raises(base.CommandError, match="OIDC_OP_USERS_IMPORT_ENDPOINT"):
        call_command("migrate_users_to_accounts")


@responses.activate
def test_migrate_duplicate_merged_into_the_most_recent_holder(caplog):
    """A user whose Accounts sub is held by a more recent user should be merged into
    it, with its room memberships, recording accesses and files."""
    user = _user(10, sub="idp-sub")
    holder = _user(1, sub="accounts-sub", issuer=ISSUER)

    shared_room = RoomFactory()
    UserResourceAccessFactory(user=user, resource=shared_room, role=RoleChoices.OWNER)
    UserResourceAccessFactory(
        user=holder, resource=shared_room, role=RoleChoices.MEMBER
    )
    own_access = UserResourceAccessFactory(user=user)
    recording_access = UserRecordingAccessFactory(user=user)
    file = FileFactory(creator=user)

    _mock_accounts({"idp-sub": "accounts-sub"})

    with caplog.at_level(logging.INFO):
        call_command("migrate_users_to_accounts")

    assert f"User {user.pk} merged into user {holder.pk}" in caplog.text
    assert not User.objects.filter(pk=user.pk).exists()
    holder.refresh_from_db()
    assert holder.sub == "accounts-sub"
    assert holder.issuer == ISSUER

    assert ResourceAccess.objects.filter(user=holder).count() == 2
    assert (
        ResourceAccess.objects.get(user=holder, resource=shared_room).role
        == RoleChoices.OWNER
    )
    own_access.refresh_from_db()
    assert own_access.user == holder
    recording_access.refresh_from_db()
    assert recording_access.user == holder
    file.refresh_from_db()
    assert file.creator == holder


@responses.activate
def test_migrate_duplicate_merged_into_the_most_recent_user(caplog):
    """A user more recent than the holder of its Accounts sub should be the one
    kept, and get the Accounts sub once the holder is merged into it."""
    holder = _user(10, sub="accounts-sub", issuer=ISSUER)
    user = _user(1, sub="idp-sub")

    recording = RecordingFactory()
    UserRecordingAccessFactory(user=holder, recording=recording, role=RoleChoices.OWNER)
    UserRecordingAccessFactory(user=user, recording=recording, role=RoleChoices.MEMBER)
    room_access = UserResourceAccessFactory(user=holder)
    file = FileFactory(creator=holder)

    _mock_accounts({"idp-sub": "accounts-sub"})

    with caplog.at_level(logging.INFO):
        call_command("migrate_users_to_accounts")

    assert f"User {holder.pk} merged into user {user.pk}" in caplog.text
    assert not User.objects.filter(pk=holder.pk).exists()
    user.refresh_from_db()
    assert user.sub == "accounts-sub"
    assert user.issuer == ISSUER

    assert (
        RecordingAccess.objects.get(user=user, recording=recording).role
        == RoleChoices.OWNER
    )
    room_access.refresh_from_db()
    assert room_access.user == user
    file.refresh_from_db()
    assert file.creator == user


@responses.activate
@pytest.mark.parametrize("privilege", ["is_staff", "is_superuser"])
def test_migrate_duplicate_keeps_the_privileged_holder(privilege):
    """A staff or superuser holder should be kept, even when the user is more
    recent."""
    holder = _user(10, sub="accounts-sub", issuer=ISSUER, **{privilege: True})
    user = _user(1, sub="idp-sub")
    room_access = UserResourceAccessFactory(user=user)
    _mock_accounts({"idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts")

    assert not User.objects.filter(pk=user.pk).exists()
    holder.refresh_from_db()
    assert holder.sub == "accounts-sub"
    assert getattr(holder, privilege) is True
    room_access.refresh_from_db()
    assert room_access.user == holder


@responses.activate
def test_migrate_duplicate_keeps_the_user_with_an_email():
    """A holder without an email, as the external API creates, should be merged into
    the user even when it is more recent: the user keeps its email, names, language
    and timezone."""
    user = _user(
        10,
        sub="idp-sub",
        email="user@example.com",
        full_name="Jane Doe",
        short_name="Jane",
        language="fr-fr",
        timezone="Europe/Paris",
    )
    holder = _user(1, sub="accounts-sub", email=None, full_name=None, short_name=None)
    room_access = UserResourceAccessFactory(user=holder)
    _mock_accounts({"idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts")

    assert list(User.objects.all()) == [user]
    user.refresh_from_db()
    assert (user.sub, user.issuer) == ("accounts-sub", ISSUER)
    assert user.email == "user@example.com"
    assert (user.full_name, user.short_name) == ("Jane Doe", "Jane")
    assert (user.language, str(user.timezone)) == ("fr-fr", "Europe/Paris")
    room_access.refresh_from_db()
    assert room_access.user == user


@responses.activate
def test_migrate_duplicate_created_at_the_same_time_keeps_the_greater_id():
    """Between two users created at the same time, the one with the greater id
    should be kept."""
    user = UserFactory(id=uuid.UUID(int=2), sub="idp-sub")
    holder = UserFactory(id=uuid.UUID(int=1), sub="accounts-sub", issuer=ISSUER)
    User.objects.filter(pk__in=[user.pk, holder.pk]).update(created_at=timezone.now())
    _mock_accounts({"idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts")

    user.refresh_from_db()
    assert list(User.objects.all()) == [user]
    assert (user.sub, user.issuer) == ("accounts-sub", ISSUER)


@responses.activate
def test_migrate_duplicates_of_a_kept_holder_in_two_batches():
    """Two users merged into the holder of their Accounts sub, one batch after the
    other, should both end in the holder, which keeps the sub."""
    first = _user(10, sub="first-idp-sub")
    second = _user(5, sub="second-idp-sub")
    holder = _user(1, sub="accounts-sub", issuer=ISSUER)
    accesses = [UserResourceAccessFactory(user=u) for u in (first, second)]
    _mock_accounts({"first-idp-sub": "accounts-sub", "second-idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts", batch_size=1)

    assert list(User.objects.all()) == [holder]
    holder.refresh_from_db()
    assert (holder.sub, holder.issuer) == ("accounts-sub", ISSUER)
    for access in accesses:
        access.refresh_from_db()
        assert access.user == holder


@responses.activate
def test_migrate_duplicate_of_a_holder_losing_the_sub_is_left(caplog):
    """A user should not be merged with a holder which no longer holds its Accounts
    sub once the batch is stored."""
    user = _user(10, sub="idp-sub")
    holder = _user(1, sub="former-accounts-sub")
    _mock_accounts(
        {"idp-sub": "former-accounts-sub", "former-accounts-sub": "accounts-sub"}
    )

    with caplog.at_level(logging.WARNING):
        call_command("migrate_users_to_accounts")

    assert (
        f"User {user.pk}: duplicate of user {holder.pk} left for a next run"
        in caplog.text
    )
    user.refresh_from_db()
    holder.refresh_from_db()
    assert (user.sub, user.issuer) == ("idp-sub", None)
    assert (holder.sub, holder.issuer) == ("accounts-sub", ISSUER)


@responses.activate
def test_migrate_user_taking_its_accounts_sub_while_sent():
    """A user who took its Accounts sub while its batch was sent to Accounts, by
    signing in, is its own holder: it should be kept, with what it owns."""
    user = UserFactory(sub="idp-sub")
    room_access = UserResourceAccessFactory(user=user)

    def answer(request):
        User.objects.filter(pk=user.pk).update(sub="accounts-sub")
        result = {
            "pk": str(user.pk),
            "status": "identity_provider",
            "accounts_sub": "accounts-sub",
        }
        return 200, {}, json.dumps({"results": [result]})

    responses.add_callback(
        responses.POST, ENDPOINT, callback=answer, content_type="application/json"
    )

    call_command("migrate_users_to_accounts")

    user.refresh_from_db()
    assert (user.sub, user.issuer) == ("accounts-sub", ISSUER)
    room_access.refresh_from_db()
    assert room_access.user == user


@responses.activate
def test_migrate_duplicate_kept_user_inherits_flags_and_room_settings():
    """The kept user should be deactivated and a device when the other was, and
    take the default room settings it does not have."""
    holder = _user(
        10,
        sub="accounts-sub",
        issuer=ISSUER,
        is_active=False,
        is_device=True,
        default_room_access_level="trusted",
        default_room_configuration={"can_publish": False},
        default_room_encryption_mode="basic",
    )
    user = _user(1, sub="idp-sub")
    _mock_accounts({"idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts")

    assert not User.objects.filter(pk=holder.pk).exists()
    user.refresh_from_db()
    assert user.sub == "accounts-sub"
    assert user.is_active is False
    assert user.is_device is True
    assert user.default_room_access_level == "trusted"
    assert user.default_room_configuration == {"can_publish": False}
    assert user.default_room_encryption_mode == "basic"


@responses.activate
def test_migrate_duplicate_kept_user_keeps_its_own_room_settings():
    """The kept user should keep the default room settings it has."""
    user = _user(
        10,
        sub="idp-sub",
        default_room_access_level="trusted",
        default_room_configuration={"can_publish": False},
    )
    holder = _user(
        1,
        sub="accounts-sub",
        issuer=ISSUER,
        default_room_access_level="public",
        default_room_configuration={"can_publish": True},
        default_room_encryption_mode="basic",
    )
    _mock_accounts({"idp-sub": "accounts-sub"})

    call_command("migrate_users_to_accounts")

    assert not User.objects.filter(pk=user.pk).exists()
    holder.refresh_from_db()
    assert holder.is_active is True
    assert holder.is_device is False
    assert holder.default_room_access_level == "public"
    assert holder.default_room_configuration == {"can_publish": True}
    assert holder.default_room_encryption_mode == "basic"


@responses.activate
def test_migrate_three_users_of_a_person_are_merged_in_two_runs(caplog):
    """Two users of a batch sharing the holder of their Accounts sub should not
    break the run: the second one is left for the next run, once the first one
    replaced the holder."""
    holder = _user(10, sub="accounts-sub", issuer=ISSUER)
    first = _user(5, sub="first-idp-sub")
    second = _user(1, sub="second-idp-sub")
    accesses = [UserResourceAccessFactory(user=u) for u in (holder, first, second)]
    _mock_accounts({"first-idp-sub": "accounts-sub", "second-idp-sub": "accounts-sub"})

    with caplog.at_level(logging.WARNING):
        call_command("migrate_users_to_accounts")

    assert (
        f"User {second.pk}: duplicate of user {holder.pk} left for a next run"
        in caplog.text
    )
    assert "failed" not in caplog.text
    assert not User.objects.filter(pk=holder.pk).exists()
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.sub, first.issuer) == ("accounts-sub", ISSUER)
    assert (second.sub, second.issuer) == ("second-idp-sub", None)

    call_command("migrate_users_to_accounts")

    assert list(User.objects.all()) == [second]
    second.refresh_from_db()
    assert (second.sub, second.issuer) == ("accounts-sub", ISSUER)
    for access in accesses:
        access.refresh_from_db()
        assert access.user == second


@responses.activate
def test_migrate_user_merged_away_at_the_end_of_a_batch():
    """A user merged into the holder of its Accounts sub, and deleted, should not
    prevent the command from fetching the batch after it."""
    user = _user(10, sub="idp-sub")
    holder = _user(1, sub="accounts-sub", issuer=ISSUER)
    other = _user(5, sub="other-idp-sub")
    _mock_accounts({"idp-sub": "accounts-sub", "other-idp-sub": "other-accounts-sub"})

    call_command("migrate_users_to_accounts", batch_size=1)

    assert len(responses.calls) == 2
    assert not User.objects.filter(pk=user.pk).exists()
    assert User.objects.filter(pk=holder.pk).exists()
    other.refresh_from_db()
    assert (other.sub, other.issuer) == ("other-accounts-sub", ISSUER)


@responses.activate
@mock.patch(
    "core.management.commands.migrate_users_to_accounts.merge_users",
    side_effect=Exception("forced failure"),
)
def test_migrate_failed_merge_is_rolled_back_alone(mock_merge_users, caplog):
    """A merge that fails should leave both users as they were, be logged, and not
    prevent the other users of the batch from being migrated."""
    holder = _user(
        10, sub="accounts-sub", issuer=ISSUER, default_room_access_level="trusted"
    )
    user = _user(5, sub="idp-sub")
    other = _user(1, sub="other-idp-sub")
    room_access = UserResourceAccessFactory(user=holder)
    _mock_accounts({"idp-sub": "accounts-sub", "other-idp-sub": "other-accounts-sub"})

    with caplog.at_level(logging.ERROR):
        call_command("migrate_users_to_accounts")

    mock_merge_users.assert_called_once()
    assert f"User {user.pk}: merge with user {holder.pk} failed" in caplog.text

    holder.refresh_from_db()
    user.refresh_from_db()
    assert (holder.sub, holder.issuer) == ("accounts-sub", ISSUER)
    assert (user.sub, user.issuer) == ("idp-sub", None)
    assert user.default_room_access_level is None
    room_access.refresh_from_db()
    assert room_access.user == holder

    other.refresh_from_db()
    assert (other.sub, other.issuer) == ("other-accounts-sub", ISSUER)


@responses.activate
def test_migrate_dry_run_merges_nothing():
    """A dry run should neither store a sub nor merge a duplicate."""
    user = _user(10, sub="idp-sub")
    holder = _user(1, sub="accounts-sub", issuer=ISSUER)
    other = UserFactory(sub="other-idp-sub")
    room_access = UserResourceAccessFactory(user=user)
    _mock_accounts({"idp-sub": "accounts-sub", "other-idp-sub": "other-accounts-sub"})

    call_command("migrate_users_to_accounts", dry_run=True)

    assert json.loads(responses.calls[0].request.body)["dry_run"] is True
    user.refresh_from_db()
    holder.refresh_from_db()
    other.refresh_from_db()
    assert user.sub == "idp-sub"
    assert holder.sub == "accounts-sub"
    assert (other.sub, other.issuer) == ("other-idp-sub", None)
    room_access.refresh_from_db()
    assert room_access.user == user
