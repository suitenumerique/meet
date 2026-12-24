"""
Test rooms API endpoints in the Meet core app: update.
"""

import random
from datetime import timedelta
from unittest.mock import patch

from django.test.utils import override_settings
from django.utils import timezone

import pytest
from rest_framework.test import APIClient

from ...api import viewsets
from ...audit.testing import find_events
from ...factories import RecordingFactory, RoomFactory, UserFactory
from ...models import EncryptionMode, Room, RoomAccessLevel
from ...services.room_management import (
    RoomManagement,
    RoomManagementException,
    RoomNotFoundException,
)
from ..utils import generate_user_access_token

pytestmark = pytest.mark.django_db


@pytest.fixture(name="mock_sync_dispatch_rule")
def mock_sync_dispatch_rule_fixture():
    """Keep a change of encryption mode from reaching LiveKit SIP."""
    with patch.object(RoomManagement, "sync_dispatch_rule") as mock_sync_dispatch_rule:
        yield mock_sync_dispatch_rule


def test_api_rooms_update_anonymous():
    """Anonymous users should not be allowed to update a room."""
    room = RoomFactory(name="Old name")
    client = APIClient()

    response = client.put(
        f"/api/v1.0/rooms/{room.id!s}/",
        {
            "name": "New name",
        },
    )
    assert response.status_code == 401
    room.refresh_from_db()
    assert room.name == "Old name"
    assert room.slug == "old-name"


def test_api_rooms_update_authenticated(audit_events):
    """
    Authenticated users should not be allowed to update a room. The refused update
    names the room it was aimed at.
    """
    user = UserFactory()
    room = RoomFactory(name="Old name")
    client = APIClient()
    client.force_login(user)

    response = client.put(
        f"/api/v1.0/rooms/{room.id!s}/",
        {
            "name": "New name",
        },
    )
    assert response.status_code == 403
    room.refresh_from_db()
    assert room.name == "Old name"
    assert room.slug == "old-name"

    [event] = find_events(audit_events, "room.update")

    assert event["event"]["type"] == ["change", "denied"]
    assert event["event"]["reason"] == "permission_denied"
    assert event["lasuite"]["outcome"] == "denied"
    assert event["user"]["id"] == str(user.pk)
    assert event["entity"]["target"]["id"] == str(room.pk)
    assert "details" not in event["lasuite"]


def test_api_rooms_update_members(audit_events):
    """
    Users who are members of a room but not administrators should
    not be allowed to update it. The refused update names the room it was aimed at.
    """
    user = UserFactory()
    room = RoomFactory(
        access_level=RoomAccessLevel.PUBLIC, name="Old name", users=[(user, "member")]
    )
    client = APIClient()
    client.force_login(user)

    response = client.put(
        f"/api/v1.0/rooms/{room.id!s}/",
        {
            "name": "New name",
            "slug": "should-be-ignored",
            "access_level": RoomAccessLevel.RESTRICTED,
            "configuration": {"can_publish_sources": ["camera", "microphone"]},
        },
        format="json",
    )
    assert response.status_code == 403
    room.refresh_from_db()
    assert room.name == "Old name"
    assert room.slug == "old-name"
    assert room.access_level != RoomAccessLevel.RESTRICTED
    assert room.configuration == {}

    [event] = find_events(audit_events, "room.update")

    assert event["event"]["type"] == ["change", "denied"]
    assert event["event"]["reason"] == "permission_denied"
    assert event["lasuite"]["outcome"] == "denied"
    assert event["user"]["id"] == str(user.pk)
    assert event["entity"]["target"]["id"] == str(room.pk)
    assert "details" not in event["lasuite"]


@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_administrators(mock_update_metadata, audit_events):
    """
    Should sync LiveKit metadata when both configuration and access level change.
    The update records what changed and the previous access level.
    """
    user = UserFactory()
    room = RoomFactory(
        access_level=RoomAccessLevel.RESTRICTED,
        users=[(user, random.choice(["administrator", "owner"]))],
        configuration={"can_publish_sources": ["camera"]},
    )
    client = APIClient()
    client.force_login(user)

    response = client.put(
        f"/api/v1.0/rooms/{room.id!s}/",
        {
            "name": "New name",
            "slug": "should-be-ignored",
            "access_level": RoomAccessLevel.PUBLIC,
            "configuration": {"can_publish_sources": ["camera", "microphone"]},
        },
        format="json",
    )
    assert response.status_code == 200
    assert "livekit" not in response.json()
    room.refresh_from_db()
    assert room.name == "New name"
    assert room.slug == "new-name"
    assert room.access_level == RoomAccessLevel.PUBLIC
    assert room.configuration == {"can_publish_sources": ["camera", "microphone"]}

    mock_update_metadata.assert_called_once_with(
        room_name=str(room.id),
        metadata={
            "access_level": "public",
            "configuration": {"can_publish_sources": ["camera", "microphone"]},
            "encryption_mode": "none",
        },
    )

    [event] = find_events(audit_events, "room.update")

    assert event["event"]["type"] == ["change"]
    assert event["event"]["outcome"] == "success"
    assert event["user"]["id"] == str(user.pk)
    assert event["entity"]["target"]["id"] == str(room.pk)
    assert event["entity"]["target"]["raw"]["slug"] == "new-name"
    assert event["entity"]["target"]["raw"]["access_level"] == "public"
    assert event["lasuite"]["details"] == {
        "updated_fields": ["access_level", "configuration"],
        "previous_access_level": "restricted",
        "previous_encryption_mode": "none",
    }


@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_administrators_configuration_only(mock_update_metadata):
    """Should sync LiveKit metadata when only configuration changes."""
    user = UserFactory()
    room = RoomFactory(
        access_level=RoomAccessLevel.RESTRICTED,
        users=[(user, random.choice(["administrator", "owner"]))],
        configuration={},
    )
    client = APIClient()
    client.force_login(user)

    response = client.put(
        f"/api/v1.0/rooms/{room.id!s}/",
        {
            "name": "New name",
            "slug": "should-be-ignored",
            "configuration": {"can_publish_sources": ["camera", "microphone"]},
        },
        format="json",
    )
    assert response.status_code == 200
    room.refresh_from_db()
    assert room.name == "New name"
    assert room.slug == "new-name"
    assert room.access_level == RoomAccessLevel.RESTRICTED
    assert room.configuration == {"can_publish_sources": ["camera", "microphone"]}

    mock_update_metadata.assert_called_once_with(
        room_name=str(room.id),
        metadata={
            "access_level": "restricted",
            "configuration": {"can_publish_sources": ["camera", "microphone"]},
            "encryption_mode": "none",
        },
    )


@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_administrators_access_level_only(mock_update_metadata):
    """Should sync LiveKit metadata when only access level changes."""
    user = UserFactory()
    room = RoomFactory(
        access_level=RoomAccessLevel.RESTRICTED,
        users=[(user, random.choice(["administrator", "owner"]))],
        configuration={"can_publish_sources": ["camera"]},
    )
    client = APIClient()
    client.force_login(user)

    response = client.put(
        f"/api/v1.0/rooms/{room.id!s}/",
        {
            "name": "New name",
            "access_level": RoomAccessLevel.PUBLIC,
        },
        format="json",
    )
    assert response.status_code == 200
    room.refresh_from_db()
    assert room.name == "New name"
    assert room.slug == "new-name"
    assert room.access_level == RoomAccessLevel.PUBLIC
    assert room.configuration == {"can_publish_sources": ["camera"]}

    mock_update_metadata.assert_called_once_with(
        room_name=str(room.id),
        metadata={
            "access_level": "public",
            "configuration": {"can_publish_sources": ["camera"]},
            "encryption_mode": "none",
        },
    )


@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_administrators_name_only(mock_update_metadata, audit_events):
    """
    Should not sync LiveKit metadata when neither configuration nor access level changes.
    The update is still recorded, with no updated field.
    """
    user = UserFactory()
    room = RoomFactory(
        name="Old name",
        access_level=RoomAccessLevel.PUBLIC,
        configuration={"can_publish_sources": ["camera"]},
        users=[(user, random.choice(["administrator", "owner"]))],
    )
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"name": "New name"},
        format="json",
    )
    assert response.status_code == 200
    room.refresh_from_db()
    assert room.name == "New name"
    assert room.slug == "new-name"
    # Unrelated fields untouched
    assert room.access_level == RoomAccessLevel.PUBLIC
    assert room.configuration == {"can_publish_sources": ["camera"]}

    mock_update_metadata.assert_not_called()

    [event] = find_events(audit_events, "room.update")

    assert event["event"]["type"] == ["change"]
    assert event["entity"]["target"]["id"] == str(room.pk)
    assert event["lasuite"]["details"] == {
        "updated_fields": [],
        "previous_access_level": "public",
        "previous_encryption_mode": "none",
    }


@pytest.mark.parametrize("method", ["put", "patch"])
def test_api_rooms_update_last_started_at_ignored(method):
    """Should ignore a "last_started_at" value sent by a client.

    The field is only ever written by the LiveKit "room_started" webhook: it is not
    declared on the serializer and is "editable=False" on the model. A client must
    not be able to keep a room alive by postponing its last start date.
    """
    user = UserFactory()
    last_started_at = timezone.now() - timedelta(days=30)
    room = RoomFactory(
        name="Old name",
        last_started_at=last_started_at,
        users=[(user, random.choice(["administrator", "owner"]))],
    )
    client = APIClient()
    client.force_login(user)

    response = getattr(client, method)(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"name": "New name", "last_started_at": timezone.now().isoformat()},
        format="json",
    )

    assert response.status_code == 200
    assert "last_started_at" not in response.json()

    room.refresh_from_db()
    # The rest of the payload was applied, so the request was not simply rejected
    assert room.name == "New name"
    assert room.last_started_at == last_started_at


@pytest.mark.parametrize(
    "configuration",
    [
        {"can_publish_sources": ["camera", "microphone"]},
        {
            "can_publish_sources": [
                "camera",
                "microphone",
                "screen_share",
                "screen_share_audio",
            ]
        },
        {"can_publish_sources": []},
        {"can_publish_sources": None},
        {"can_publish_sources": None, "everyone_can_mute": True},
        {"can_publish_sources": None, "everyone_can_mute": False},
        {"can_publish_sources": None, "everyone_can_mute": "yes"},
        {"can_publish_sources": None, "everyone_can_mute": "1"},
    ],
)
@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_configuration_valid(mock_update_metadata, configuration):
    """Administrators should be allowed to set valid configurations."""
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")], configuration={})
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"configuration": configuration},
        format="json",
    )
    assert response.status_code == 200
    room.refresh_from_db()
    assert room.configuration == configuration

    mock_update_metadata.assert_called_once()


@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_configuration_unchanged_empty(mock_update_metadata):
    """Should not sync LiveKit metadata when patching an already empty configuration."""
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")], configuration={})
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"configuration": {}},
        format="json",
    )
    assert response.status_code == 200
    room.refresh_from_db()
    assert room.configuration == {}

    mock_update_metadata.assert_not_called()


def test_api_rooms_update_configuration_extra_keys_rejected():
    """Extra keys in configuration should be rejected."""
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {
            "configuration": {
                "can_publish_sources": ["camera"],
                "arbitrary_key": "value",
            }
        },
        format="json",
    )
    assert response.status_code == 400
    room.refresh_from_db()
    assert room.configuration == {}


@pytest.mark.parametrize("invalid_source", ["invalid_source", "CAMERA"])
def test_api_rooms_update_configuration_invalid_source_value(invalid_source):
    """Invalid source values should be rejected."""
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"configuration": {"can_publish_sources": [invalid_source]}},
        format="json",
    )
    assert response.status_code == 400
    room.refresh_from_db()
    assert room.configuration == {}


def test_api_rooms_update_configuration_wrong_type():
    """Configuration values with wrong types should be rejected."""
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"configuration": {"can_publish_sources": "camera"}},
        format="json",
    )
    assert response.status_code == 400
    room.refresh_from_db()
    assert room.configuration == {}


@pytest.mark.parametrize("invalid_value", ["test", [], {}])
def test_api_rooms_update_configuration_everyone_can_mute_wrong_type(invalid_value):
    """everyone_can_mute values with wrong types should be rejected."""
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"configuration": {"everyone_can_mute": invalid_value}},
        format="json",
    )
    assert response.status_code == 400
    room.refresh_from_db()
    assert room.configuration == {}


def test_api_rooms_update_administrators_of_another():
    """
    Being administrator or owner of a room should not grant authorization to update
    another room.
    """
    user = UserFactory()
    RoomFactory(users=[(user, random.choice(["administrator", "owner"]))])
    other_room = RoomFactory(name="Old name")
    client = APIClient()
    client.force_login(user)

    response = client.put(
        f"/api/v1.0/rooms/{other_room.id!s}/",
        {"name": "New name", "slug": "should-be-ignored"},
    )
    assert response.status_code, 403
    other_room.refresh_from_db()
    assert other_room.name == "Old name"
    assert other_room.slug == "old-name"


@pytest.mark.parametrize("exception", [RoomNotFoundException, RoomManagementException])
@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_livekit_sync_failure(mock_update_metadata, exception):
    """Should not fail the API request when the LiveKit metadata sync fails."""
    mock_update_metadata.side_effect = exception
    user = UserFactory()
    room = RoomFactory(
        users=[(user, random.choice(["administrator", "owner"]))],
        configuration={},
    )
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"configuration": {"can_publish_sources": ["camera"]}},
        format="json",
    )
    assert response.status_code == 200
    room.refresh_from_db()
    assert room.configuration == {"can_publish_sources": ["camera"]}

    mock_update_metadata.assert_called_once_with(
        room_name=str(room.id),
        metadata={
            "access_level": room.access_level,
            "configuration": {"can_publish_sources": ["camera"]},
            "encryption_mode": "none",
        },
    )


@pytest.mark.parametrize("privileged_role", ["administrator", "owner"])
def test_api_rooms_update_authenticated_with_user_access_token(privileged_role):
    """Role-based permissions apply unchanged with a user access token."""
    user = UserFactory()
    room = RoomFactory(users=[(user, "member")])

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {generate_user_access_token(user)}")

    # A simple member cannot update the room
    response = client.patch(f"/api/v1.0/rooms/{room.id!s}/", {"name": "new name"})
    assert response.status_code == 403

    # An administrator or an owner can
    room.accesses.filter(user=user).update(role=privileged_role)
    response = client.patch(f"/api/v1.0/rooms/{room.id!s}/", {"name": "new name"})
    assert response.status_code == 200
    assert "livekit" not in response.json()
    room.refresh_from_db()
    assert room.name == "new name"


@patch.object(RoomManagement, "sync_room_metadata")
def test_api_rooms_update_soft_deleted_after_load(mock_sync_room_metadata):
    """A room soft deleted while an update is in flight should not be restored."""
    user = UserFactory()
    room = RoomFactory(
        name="Old name",
        access_level=RoomAccessLevel.RESTRICTED,
        users=[(user, "owner")],
    )

    original_get_object = viewsets.RoomViewSet.get_object

    def soft_delete_after_load(self):
        loaded_room = original_get_object(self)
        Room.all_objects.get(pk=loaded_room.pk).soft_delete()
        return loaded_room

    client = APIClient()
    client.force_login(user)

    with patch.object(viewsets.RoomViewSet, "get_object", soft_delete_after_load):
        response = client.patch(
            f"/api/v1.0/rooms/{room.id!s}/",
            {"name": "New name", "access_level": RoomAccessLevel.PUBLIC},
        )

    assert response.status_code == 410
    assert response.json() == {"detail": "This room has been deleted."}

    refreshed_room = Room.all_objects.get(pk=room.pk)
    assert refreshed_room.deleted_at is not None
    assert refreshed_room.name == "Old name"
    assert refreshed_room.access_level == RoomAccessLevel.RESTRICTED

    mock_sync_room_metadata.assert_not_called()


@patch.object(
    RoomManagement, "sync_room_metadata", side_effect=RuntimeError("LiveKit down")
)
def test_api_rooms_update_crashing_is_audited(mock_sync_room_metadata, audit_events):
    """An update saved but not synced to LiveKit is recorded as a failure."""
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")], access_level=RoomAccessLevel.TRUSTED)
    client = APIClient()
    client.force_login(user)

    with pytest.raises(RuntimeError):
        client.patch(
            f"/api/v1.0/rooms/{room.id!s}/",
            {"access_level": RoomAccessLevel.RESTRICTED},
            format="json",
        )

    mock_sync_room_metadata.assert_called_once()
    [event] = find_events(audit_events, "room.update")

    assert event["event"]["reason"] == "internal_error"
    assert event["lasuite"]["outcome"] == "failure"
    assert event["entity"]["target"]["id"] == str(room.pk)
    assert event["entity"]["target"]["raw"]["access_level"] == "restricted"
    assert event["http"]["response"] == {"status_code": 500}
    assert event["error"] == {"type": "builtins.RuntimeError"}
    assert event["lasuite"]["details"] == {
        "updated_fields": ["access_level"],
        "previous_access_level": "trusted",
        "previous_encryption_mode": "none",
    }


@pytest.mark.parametrize(
    ("previous_mode", "new_mode"), [("none", "basic"), ("basic", "none")]
)
@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_encryption_mode(
    mock_update_metadata, mock_sync_dispatch_rule, previous_mode, new_mode, settings
):
    """Administrators and owners can enable and disable a room's encryption,
    which is advertised to the participants through the LiveKit room metadata
    and applied to the SIP dispatch rule of the room."""
    settings.ENCRYPTION_ENABLED = True
    user = UserFactory()
    room = RoomFactory(
        access_level=RoomAccessLevel.PUBLIC,
        encryption_mode=previous_mode,
        users=[(user, random.choice(["administrator", "owner"]))],
    )
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"encryption_mode": new_mode},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["encryption_mode"] == new_mode
    room.refresh_from_db()
    assert room.encryption_mode == new_mode
    # The access level does not depend on the encryption
    assert room.access_level == RoomAccessLevel.PUBLIC

    mock_update_metadata.assert_called_once_with(
        room_name=str(room.id),
        metadata={
            "access_level": "public",
            "configuration": {},
            "encryption_mode": new_mode,
        },
    )
    mock_sync_dispatch_rule.assert_called_once_with(room, is_live=True)


@pytest.mark.parametrize(
    ("previous_mode", "new_mode"), [("none", "basic"), ("basic", "none")]
)
@patch.object(RoomManagement, "update_metadata", side_effect=RoomNotFoundException)
def test_api_rooms_update_encryption_mode_room_not_live(
    mock_update_metadata, mock_sync_dispatch_rule, previous_mode, new_mode, settings
):
    """The SIP dispatch rule should be synced knowing that the room is not live."""
    settings.ENCRYPTION_ENABLED = True
    user = UserFactory()
    room = RoomFactory(encryption_mode=previous_mode, users=[(user, "owner")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"encryption_mode": new_mode},
        format="json",
    )

    assert response.status_code == 200
    mock_update_metadata.assert_called_once()
    mock_sync_dispatch_rule.assert_called_once_with(room, is_live=False)


@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_other_fields_keep_dispatch_rule(
    mock_update_metadata, mock_sync_dispatch_rule, settings
):
    """The SIP dispatch rule should be left alone when the encryption mode is
    not what changed."""
    settings.ENCRYPTION_ENABLED = True
    user = UserFactory()
    room = RoomFactory(
        access_level=RoomAccessLevel.PUBLIC,
        encryption_mode="basic",
        users=[(user, "owner")],
    )
    client = APIClient()
    client.force_login(user)

    response = client.put(
        f"/api/v1.0/rooms/{room.id!s}/",
        {
            "name": "New name",
            "access_level": RoomAccessLevel.RESTRICTED,
            "encryption_mode": "basic",
        },
        format="json",
    )

    assert response.status_code == 200
    mock_update_metadata.assert_called_once()
    mock_sync_dispatch_rule.assert_not_called()


@patch.object(RoomManagement, "sync_room_metadata")
def test_api_rooms_update_encryption_mode_members(mock_sync_room_metadata, settings):
    """Members should not be allowed to change a room's encryption."""
    settings.ENCRYPTION_ENABLED = True
    user = UserFactory()
    room = RoomFactory(encryption_mode="basic", users=[(user, "member")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"encryption_mode": "none"},
        format="json",
    )

    assert response.status_code == 403
    room.refresh_from_db()
    assert room.encryption_mode == EncryptionMode.BASIC
    mock_sync_room_metadata.assert_not_called()


@patch.object(RoomManagement, "sync_room_metadata")
def test_api_rooms_update_encryption_mode_enable_disabled(
    mock_sync_room_metadata, settings
):
    """A room cannot be encrypted when encryption is disabled on the server."""
    settings.ENCRYPTION_ENABLED = False
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"encryption_mode": "basic"},
        format="json",
    )

    assert response.status_code == 400
    assert response.json() == {
        "encryption_mode": ["Encryption is not enabled on this server."]
    }
    room.refresh_from_db()
    assert room.encryption_mode == EncryptionMode.NONE
    mock_sync_room_metadata.assert_not_called()


@patch.object(RoomManagement, "sync_room_metadata")
def test_api_rooms_update_encryption_mode_disable_disabled(
    mock_sync_room_metadata, mock_sync_dispatch_rule, settings
):
    """A room's encryption can still be disabled once it is disabled on the server."""
    settings.ENCRYPTION_ENABLED = False
    user = UserFactory()
    room = RoomFactory(encryption_mode="basic", users=[(user, "owner")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"encryption_mode": "none"},
        format="json",
    )

    assert response.status_code == 200
    room.refresh_from_db()
    assert room.encryption_mode == EncryptionMode.NONE
    mock_sync_room_metadata.assert_called_once()
    mock_sync_dispatch_rule.assert_called_once()


@patch.object(RoomManagement, "sync_room_metadata")
def test_api_rooms_update_encryption_mode_kept_disabled(
    mock_sync_room_metadata, settings
):
    """An encrypted room can be updated with its own mode once encryption is
    disabled on the server."""
    settings.ENCRYPTION_ENABLED = False
    user = UserFactory()
    room = RoomFactory(
        name="Old name", encryption_mode="basic", users=[(user, "owner")]
    )
    client = APIClient()
    client.force_login(user)

    response = client.put(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"name": "New name", "encryption_mode": "basic"},
        format="json",
    )

    assert response.status_code == 200
    room.refresh_from_db()
    assert room.name == "New name"
    assert room.encryption_mode == EncryptionMode.BASIC
    mock_sync_room_metadata.assert_not_called()


@pytest.mark.parametrize("status", ["initiated", "active"])
@patch.object(RoomManagement, "sync_room_metadata")
def test_api_rooms_update_encryption_mode_while_recording(
    mock_sync_room_metadata, mock_sync_dispatch_rule, status, settings
):
    """A room cannot be encrypted while it is being recorded."""
    settings.ENCRYPTION_ENABLED = True
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")])
    RecordingFactory(room=room, status=status)
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"encryption_mode": "basic"},
        format="json",
    )

    assert response.status_code == 400
    assert response.json() == {
        "encryption_mode": ["A room cannot be encrypted while it is being recorded."]
    }
    room.refresh_from_db()
    assert room.encryption_mode == EncryptionMode.NONE
    mock_sync_room_metadata.assert_not_called()
    mock_sync_dispatch_rule.assert_not_called()


@pytest.mark.parametrize("status", ["stopped", "saved", "failed_to_start", "aborted"])
@patch.object(RoomManagement, "sync_room_metadata")
def test_api_rooms_update_encryption_mode_after_recording(
    mock_sync_room_metadata, mock_sync_dispatch_rule, status, settings
):
    """A room can be encrypted once its recordings are over."""
    settings.ENCRYPTION_ENABLED = True
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")])
    RecordingFactory(room=room, status=status)
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"encryption_mode": "basic"},
        format="json",
    )

    assert response.status_code == 200
    room.refresh_from_db()
    assert room.encryption_mode == EncryptionMode.BASIC
    mock_sync_room_metadata.assert_called_once()
    mock_sync_dispatch_rule.assert_called_once()


@patch.object(RoomManagement, "sync_room_metadata")
def test_api_rooms_update_encryption_mode_recording_of_another_room(
    mock_sync_room_metadata, mock_sync_dispatch_rule, settings
):
    """The recording of another room should not prevent encrypting a room."""
    settings.ENCRYPTION_ENABLED = True
    user = UserFactory()
    room = RoomFactory(users=[(user, "owner")])
    RecordingFactory(status="active")
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"encryption_mode": "basic"},
        format="json",
    )

    assert response.status_code == 200
    room.refresh_from_db()
    assert room.encryption_mode == EncryptionMode.BASIC
    mock_sync_room_metadata.assert_called_once()
    mock_sync_dispatch_rule.assert_called_once()


@patch.object(RoomManagement, "update_metadata")
def test_api_rooms_update_public_not_allowed(mock_update_metadata, settings):
    """An access level the instance forbids should be rejected."""
    settings.ALLOW_PUBLIC_ROOMS = False
    user = UserFactory()
    room = RoomFactory(
        access_level=RoomAccessLevel.RESTRICTED,
        users=[(user, random.choice(["administrator", "owner"]))],
    )
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"access_level": RoomAccessLevel.PUBLIC},
        format="json",
    )

    assert response.status_code == 400
    room.refresh_from_db()
    assert room.access_level == RoomAccessLevel.RESTRICTED
    mock_update_metadata.assert_not_called()


@patch.object(RoomManagement, "sync_room_metadata")
@override_settings(ALLOW_PUBLIC_ROOMS=False)
def test_api_rooms_update_stores_the_level_it_is_given(_mock_sync_room_metadata):
    """Patching a level the admin chose stores it, the level in force included."""
    user = UserFactory()
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC, users=[(user, "owner")])
    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/rooms/{room.id!s}/",
        {"access_level": RoomAccessLevel.TRUSTED},
        format="json",
    )

    assert response.status_code == 200
    room.refresh_from_db()
    assert room.access_level == RoomAccessLevel.TRUSTED
