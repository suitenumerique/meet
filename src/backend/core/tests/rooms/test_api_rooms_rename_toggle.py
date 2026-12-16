"""
Test rooms API endpoints: toggle hand and rename participant.
"""

# pylint: disable=redefined-outer-name,unused-argument,protected-access

from unittest import mock
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.urls import reverse

import pytest
from freezegun import freeze_time
from livekit.api import TwirpError
from rest_framework import status
from rest_framework.test import APIClient

from core import utils
from core.factories import (
    RoomFactory,
    UserFactory,
    UserResourceAccessFactory,
)
from core.tests.utils import generate_user_access_token

pytestmark = pytest.mark.django_db


@pytest.fixture
def mock_livekit_client():
    """Mock LiveKit API client."""
    with mock.patch("core.utils.create_livekit_client") as mock_create:
        mock_client = mock.AsyncMock()
        mock_create.return_value = mock_client
        yield mock_client


@pytest.fixture
def room():
    """Create a room."""
    return RoomFactory()


@pytest.fixture
def user():
    """Create a user."""
    return UserFactory()


@pytest.fixture
def token(room, user):
    """Generate a real LiveKit JWT for the user in the room."""
    return utils.generate_token(room=str(room.id), user=user)


@pytest.fixture
def anonymous_token(room):
    """Generate a real LiveKit JWT for an anonymous user in the room."""
    return utils.generate_token(
        room=str(room.id),
        user=AnonymousUser(),
        participant_id="anon-participant-id",
    )


# ---
# toggle-hand
# ---


def test_toggle_hand_raise_success(mock_livekit_client, room, token):
    """Test successfully raising a participant's hand."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-token {token}",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"status": "success"}

    mock_livekit_client.room.update_participant.assert_called_once()
    mock_livekit_client.aclose.assert_called_once()


def test_toggle_hand_lower_success(mock_livekit_client, room, token):
    """Test successfully lowering a participant's hand."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": False},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"status": "success"}

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].attributes["handRaisedAt"] == ""

    mock_livekit_client.aclose.assert_called_once()


def test_toggle_hand_raise_sets_timestamp(mock_livekit_client, room, token):
    """Test that raising a hand sets a non-empty ISO timestamp as the attribute."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_200_OK

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].attributes["handRaisedAt"] != ""


def test_toggle_hand_identity_derived_from_token(
    mock_livekit_client, room, token, user
):
    """Test that the participant identity is derived from the token, not supplied by the client."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].identity == str(user.sub)


def test_toggle_hand_missing_raised_field(room, token):
    """Test toggle hand with missing raised field returns 400."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url, {}, format="json", HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}"
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "raised" in response.data


def test_toggle_hand_invalid_raised_field(room, token):
    """Test toggle hand with non-boolean raised field returns 400."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": "not-a-boolean"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST


def test_toggle_hand_forbidden_without_token(room):
    """Test toggle hand returns 403 when no LiveKit token is provided."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(url, {"raised": True}, format="json")

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_toggle_hand_forbidden_token_for_wrong_room(user):
    """Test toggle hand returns 403 when the token is scoped to a different room."""
    wrong_room = RoomFactory()
    target_room = RoomFactory()
    wrong_token = utils.generate_token(room=str(wrong_room.id), user=user)

    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": target_room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {wrong_token}",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_toggle_hand_unexpected_twirp_error(mock_livekit_client, room, token):
    """Test toggle hand when LiveKit API raises TwirpError."""
    mock_livekit_client.room.update_participant.side_effect = TwirpError(
        msg="Internal server error", code="unknown", status=500
    )

    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.data == {"error": "Failed to update participant hand state"}

    mock_livekit_client.aclose.assert_called_once()


def test_toggle_hand_raise_success_anonymous(
    mock_livekit_client, room, anonymous_token
):
    """Test successfully raising hand as an anonymous participant."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {anonymous_token}",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"status": "success"}

    mock_livekit_client.room.update_participant.assert_called_once()
    mock_livekit_client.aclose.assert_called_once()


def test_toggle_hand_lower_success_anonymous(
    mock_livekit_client, room, anonymous_token
):
    """Test successfully lowering hand as an anonymous participant."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": False},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {anonymous_token}",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"status": "success"}

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].attributes["handRaisedAt"] == ""


def test_toggle_hand_identity_derived_from_token_anonymous(
    mock_livekit_client, room, anonymous_token
):
    """Test that identity is derived from participant_id for anonymous users."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {anonymous_token}",
    )

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].identity == "anon-participant-id"


# ---
# rename
# ---


def test_rename_participant_success(mock_livekit_client, room, token):
    """Test successfully renaming a participant."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"status": "success"}

    mock_livekit_client.room.update_participant.assert_called_once()
    mock_livekit_client.aclose.assert_called_once()


def test_rename_participant_sets_correct_name(mock_livekit_client, room, token):
    """Test that rename passes the correct name to LiveKit."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    client.post(
        url,
        {"name": "Jane Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].name == "Jane Doe"


def test_rename_participant_uses_identity_from_token(
    mock_livekit_client, room, token, user
):
    """Test that rename derives participant identity from the LiveKit token, not the request."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].identity == str(user.sub)


def test_rename_participant_empty_name(room, token):
    """Test rename with an empty name returns 400."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url, {"name": ""}, format="json", HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}"
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "name" in response.data


def test_rename_participant_missing_name(room, token):
    """Test rename with missing name field returns 400."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url, {}, format="json", HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}"
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "name" in response.data


def test_rename_participant_name_too_long(room, token):
    """Test rename with a name exceeding 255 characters returns 400."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "a" * 256},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {
        "name": ["Ensure this field has no more than 255 characters."]
    }


def test_rename_participant_name_at_max_length(mock_livekit_client, room, token):
    """Test rename accepts a name of exactly 255 characters."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "a" * 255},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_200_OK
    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].name == "a" * 255


def test_rename_participant_name_too_long_in_bytes(mock_livekit_client, room, token):
    """Test rename rejects a name under 255 characters but over 255 UTF-8 bytes.

    LiveKit limits the name by its encoded size, so multi-byte characters
    (e.g. the Hangul filler U+3164, 3 bytes each) must be counted in bytes.
    """
    name = "J" + "\u3164" * 100
    assert len(name) < 255
    assert len(name.encode("utf-8")) > 255

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": name},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "name" in response.data
    mock_livekit_client.room.update_participant.assert_not_called()


def test_rename_participant_multibyte_name_at_max_bytes(
    mock_livekit_client, room, token
):
    """Test rename accepts a multi-byte name of exactly 255 UTF-8 bytes."""
    name = "\u3164" * 85
    assert len(name.encode("utf-8")) == 255

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": name},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_200_OK
    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].name == name


def test_rename_participant_unpaired_surrogate(mock_livekit_client, room, token):
    """Test rename with an unpaired surrogate returns 400 instead of crashing."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        '{"name": "\\ud800"}',
        content_type="application/json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {
        "name": ["Surrogate characters are not allowed: U+D800."]
    }
    mock_livekit_client.room.update_participant.assert_not_called()


def test_rename_participant_forbidden_without_token(room):
    """Test rename returns 403 when no LiveKit token is provided."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(url, {"name": "John Doe"}, format="json")

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_rename_participant_forbidden_token_for_wrong_room(user):
    """Test rename returns 403 when the token is scoped to a different room."""
    wrong_room = RoomFactory()
    target_room = RoomFactory()
    wrong_token = utils.generate_token(room=str(wrong_room.id), user=user)

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": target_room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {wrong_token}",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_rename_participant_unexpected_twirp_error(mock_livekit_client, room, token):
    """Test rename when LiveKit API raises TwirpError."""
    mock_livekit_client.room.update_participant.side_effect = TwirpError(
        msg="Internal server error", code="unknown", status=500
    )

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.data == {"error": "Failed to rename participant"}

    mock_livekit_client.aclose.assert_called_once()


@pytest.mark.parametrize("name", ["John Doe", "Admin", "Room Owner"])
def test_rename_participant_forbidden_when_display_name_edit_disabled(
    mock_livekit_client, settings, room, token, name
):
    """
    Test rename is rejected for authenticated users when the self-hoster
    disables AUTHENTICATED_PARTICIPANTS_CAN_EDIT_DISPLAY_NAME.
    """
    settings.AUTHENTICATED_PARTICIPANTS_CAN_EDIT_DISPLAY_NAME = False

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": name},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data == {
        "error": "Authenticated participants cannot edit their display name"
    }
    mock_livekit_client.room.update_participant.assert_not_called()


def test_rename_participant_allowed_when_display_name_edit_enabled(
    mock_livekit_client, settings, room, token
):
    """Test rename still works for authenticated users when the setting is enabled."""
    settings.AUTHENTICATED_PARTICIPANTS_CAN_EDIT_DISPLAY_NAME = True

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_200_OK
    mock_livekit_client.room.update_participant.assert_called_once()


def test_rename_participant_anonymous_allowed_when_display_name_edit_disabled(
    mock_livekit_client, settings, room, anonymous_token
):
    """
    Test the setting only restricts authenticated users: anonymous participants
    have no account name to fall back on and can still rename themselves.
    """
    settings.AUTHENTICATED_PARTICIPANTS_CAN_EDIT_DISPLAY_NAME = False

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "Guest User"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {anonymous_token}",
    )

    assert response.status_code == status.HTTP_200_OK
    mock_livekit_client.room.update_participant.assert_called_once()


def test_rename_participant_success_anonymous(
    mock_livekit_client, room, anonymous_token
):
    """Test successfully renaming an anonymous participant."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "Guest User"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {anonymous_token}",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"status": "success"}

    mock_livekit_client.room.update_participant.assert_called_once()
    mock_livekit_client.aclose.assert_called_once()


def test_rename_participant_uses_identity_from_token_anonymous(
    mock_livekit_client, room, anonymous_token
):
    """Test that rename derives identity from participant_id for anonymous users."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    client.post(
        url,
        {"name": "Guest User"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {anonymous_token}",
    )

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].identity == "anon-participant-id"


def test_rename_participant_sets_correct_name_anonymous(
    mock_livekit_client, room, anonymous_token
):
    """Test that rename passes the correct name to LiveKit for anonymous users."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    client.post(
        url,
        {"name": "Guest User"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {anonymous_token}",
    )

    call_kwargs = mock_livekit_client.room.update_participant.call_args
    assert call_kwargs[0][0].name == "Guest User"


def test_rename_participant_forbidden_anonymous_token_for_wrong_room(anonymous_token):
    """Test rename returns 403 when anonymous token is scoped to a different room."""
    target_room = RoomFactory()

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": target_room.id})
    response = client.post(
        url,
        {"name": "Guest User"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {anonymous_token}",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


# ---
# expired / malformed / missing room — shared cases
# ---


@pytest.fixture
@freeze_time("2023-01-15 12:00:00")
def expired_token(room, user):
    """Generate a LiveKit JWT frozen in the past, guaranteed to be expired."""
    return utils.generate_token(room=str(room.id), user=user)


def test_toggle_hand_expired_token(room, expired_token):
    """Test toggle hand returns 403 when the LiveKit token is expired."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {expired_token}",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_rename_participant_expired_token(room, expired_token):
    """Test rename returns 403 when the LiveKit token is expired."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {expired_token}",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_toggle_hand_malformed_token(room):
    """Test toggle hand returns 403 when the LiveKit token is malformed."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION="X-LiveKit-Token this-is-not-a-valid-jwt",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_toggle_hand_room_not_found(user):
    """Test toggle hand returns 404 when the room does not exist."""
    non_existent_room_id = uuid4()
    token = utils.generate_token(room=str(non_existent_room_id), user=user)

    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": non_existent_room_id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_toggle_hand_participant_not_found(mock_livekit_client, room, token):
    """Test toggle hand returns 404 when the participant no longer exists in the room."""
    mock_livekit_client.room.update_participant.side_effect = TwirpError(
        msg="participant does not exist", code="not_found", status=404
    )

    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.data == {"error": "Participant not found"}

    mock_livekit_client.aclose.assert_called_once()


def test_rename_participant_malformed_token(room):
    """Test rename returns 403 when the LiveKit token is malformed."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION="X-LiveKit-Token this-is-not-a-valid-jwt",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_rename_participant_room_not_found(user):
    """Test rename returns 404 when the room does not exist."""
    non_existent_room_id = uuid4()
    token = utils.generate_token(room=str(non_existent_room_id), user=user)

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": non_existent_room_id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_rename_participant_not_found(mock_livekit_client, room, token):
    """Test rename returns 404 when the participant no longer exists in the room."""
    mock_livekit_client.room.update_participant.side_effect = TwirpError(
        msg="participant does not exist", code="not_found", status=404
    )

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token}",
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.data == {"error": "Participant not found"}

    mock_livekit_client.aclose.assert_called_once()


@pytest.fixture
def user_access_token(user):
    """Generate a valid user access JWT, sent with the "X-LiveKit-Token" scheme."""
    return generate_user_access_token(user)


def test_toggle_hand_bearer_scheme_defers_to_next_authentication(
    mock_livekit_client, room, user, user_access_token
):
    """Test toggle hand defers a "Bearer" header instead of failing on it."""
    UserResourceAccessFactory(resource=room, user=user, role="owner")

    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {user_access_token}",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data == {"detail": "Authentication credentials were not provided."}

    mock_livekit_client.room.update_participant.assert_not_called()


def test_rename_participant_bearer_scheme_defers_to_next_authentication(
    mock_livekit_client, room, user, user_access_token
):
    """Test rename defers a "Bearer" header instead of failing on it."""
    UserResourceAccessFactory(resource=room, user=user, role="owner")

    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {user_access_token}",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data == {"detail": "Authentication credentials were not provided."}

    mock_livekit_client.room.update_participant.assert_not_called()


def test_toggle_hand_unknown_scheme_defers(mock_livekit_client, room):
    """Test toggle hand defers a scheme no backend recognizes."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION="Basic dXNlcjpwYXNzd29yZA==",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data == {"detail": "Authentication credentials were not provided."}

    mock_livekit_client.room.update_participant.assert_not_called()


def test_rename_participant_unknown_scheme_defers(mock_livekit_client, room):
    """Test rename defers a scheme no backend recognizes."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION="Basic dXNlcjpwYXNzd29yZA==",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data == {"detail": "Authentication credentials were not provided."}

    mock_livekit_client.room.update_participant.assert_not_called()


def test_toggle_hand_session_authentication_is_not_accepted(
    mock_livekit_client, room, user
):
    """Test toggle hand is not granted by a session, whatever the user's room role."""
    UserResourceAccessFactory(resource=room, user=user, role="owner")

    client = APIClient()
    client.force_authenticate(user=user)

    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(url, {"raised": True}, format="json")

    assert response.status_code == status.HTTP_403_FORBIDDEN
    mock_livekit_client.room.update_participant.assert_not_called()


def test_rename_participant_session_authentication_is_not_accepted(
    mock_livekit_client, room, user
):
    """Test rename is not granted by a session, whatever the user's room role."""
    UserResourceAccessFactory(resource=room, user=user, role="owner")

    client = APIClient()
    client.force_authenticate(user=user)

    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(url, {"name": "John Doe"}, format="json")

    assert response.status_code == status.HTTP_403_FORBIDDEN
    mock_livekit_client.room.update_participant.assert_not_called()


def test_rename_participant_livekit_scheme_is_case_insensitive(
    mock_livekit_client, room, token
):
    """Test rename claims the LiveKit scheme whatever its casing."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"x-livekit-token {token}",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"status": "success"}

    mock_livekit_client.room.update_participant.assert_called_once()


def test_toggle_hand_livekit_scheme_malformed_header_is_rejected(
    mock_livekit_client, room, token
):
    """Test toggle hand rejects a malformed header once the LiveKit scheme is claimed."""
    client = APIClient()
    url = reverse("rooms-toggle-hand", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"raised": True},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token} extra-part",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data == {
        "detail": "Authorization header must be: X-LiveKit-Token <token>"
    }

    mock_livekit_client.room.update_participant.assert_not_called()


def test_rename_participant_livekit_scheme_malformed_header_is_rejected(
    mock_livekit_client, room, token
):
    """Test rename rejects a malformed header once the LiveKit scheme is claimed."""
    client = APIClient()
    url = reverse("rooms-rename", kwargs={"pk": room.id})
    response = client.post(
        url,
        {"name": "John Doe"},
        format="json",
        HTTP_AUTHORIZATION=f"X-LiveKit-Token {token} extra-part",
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.data == {
        "detail": "Authorization header must be: X-LiveKit-Token <token>"
    }

    mock_livekit_client.room.update_participant.assert_not_called()
