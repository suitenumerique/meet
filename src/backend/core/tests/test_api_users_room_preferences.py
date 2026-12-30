"""
Test the default room preferences exposed on the users API.
"""

from django.test.utils import override_settings

import pytest
from rest_framework.test import APIClient

from core import factories

pytestmark = pytest.mark.django_db


def test_api_users_me_includes_default_room_preferences():
    """The "me" endpoint should expose the user's default room preferences."""
    user = factories.UserFactory(
        default_room_access_level="restricted",
        default_room_configuration={"everyone_can_mute": False},
    )

    client = APIClient()
    client.force_login(user)

    response = client.get("/api/v1.0/users/me/")

    assert response.status_code == 200
    content = response.json()
    assert content["default_room_access_level"] == "restricted"
    assert content["default_room_configuration"] == {"everyone_can_mute": False}


def test_api_users_me_hides_a_default_public_is_forbidden(settings):
    """A default the instance forbids reads as no default; the row keeps its value."""
    user = factories.UserFactory(default_room_access_level="public")
    settings.ALLOW_PUBLIC_ROOMS = False

    client = APIClient()
    client.force_login(user)

    response = client.get("/api/v1.0/users/me/")

    assert response.status_code == 200
    assert response.json()["default_room_access_level"] is None
    user.refresh_from_db()
    assert user.default_room_access_level == "public"


def test_api_users_update_default_room_preferences():
    """Users should be able to update their own default room preferences."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {
            "default_room_access_level": "trusted",
            "default_room_configuration": {
                "can_publish_sources": ["microphone", "camera"],
                "everyone_can_mute": False,
            },
        },
        format="json",
    )

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.default_room_access_level == "trusted"
    assert user.default_room_configuration == {
        "can_publish_sources": ["microphone", "camera"],
        "everyone_can_mute": False,
    }


def test_api_users_update_default_room_access_level_invalid():
    """An invalid access level should be rejected."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {"default_room_access_level": "invalid"},
        format="json",
    )

    assert response.status_code == 400
    user.refresh_from_db()
    assert user.default_room_access_level is None


def test_api_users_update_default_room_configuration_invalid():
    """An invalid room configuration should be rejected."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {"default_room_configuration": {"unknown_field": True}},
        format="json",
    )

    assert response.status_code == 400
    user.refresh_from_db()
    assert user.default_room_configuration == {}


def test_api_users_update_other_user_default_room_preferences_forbidden():
    """Users should not be able to update someone else's preferences."""
    user = factories.UserFactory()
    other_user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{other_user.id!s}/",
        {"default_room_access_level": "restricted"},
        format="json",
    )

    assert response.status_code == 403
    other_user.refresh_from_db()
    assert other_user.default_room_access_level is None


def test_api_users_me_includes_default_room_encryption_mode(settings):
    """The "me" endpoint should expose the user's default room encryption mode,
    which is none unless they chose otherwise."""
    settings.ENCRYPTION_ENABLED = True
    client = APIClient()

    client.force_login(factories.UserFactory())
    response = client.get("/api/v1.0/users/me/")

    assert response.status_code == 200
    assert response.json()["default_room_encryption_mode"] == "none"

    client.force_login(factories.UserFactory(default_room_encryption_mode="basic"))
    response = client.get("/api/v1.0/users/me/")

    assert response.status_code == 200
    assert response.json()["default_room_encryption_mode"] == "basic"


@pytest.mark.parametrize(
    ("previous_mode", "new_mode"), [("none", "basic"), ("basic", "none")]
)
def test_api_users_update_default_room_encryption_mode(
    previous_mode, new_mode, settings
):
    """Users should be able to choose whether their rooms are encrypted by default."""
    settings.ENCRYPTION_ENABLED = True
    user = factories.UserFactory(default_room_encryption_mode=previous_mode)

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {"default_room_encryption_mode": new_mode},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["default_room_encryption_mode"] == new_mode
    user.refresh_from_db()
    assert user.default_room_encryption_mode == new_mode


def test_api_users_update_default_room_encryption_mode_invalid(settings):
    """An encryption mode that does not exist should be rejected."""
    settings.ENCRYPTION_ENABLED = True
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {"default_room_encryption_mode": "advanced"},
        format="json",
    )

    assert response.status_code == 400
    user.refresh_from_db()
    assert user.default_room_encryption_mode == "none"


def test_api_users_update_default_room_encryption_mode_disabled(settings):
    """Users should not be able to encrypt their rooms by default when encryption
    is disabled on the server."""
    settings.ENCRYPTION_ENABLED = False
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {"default_room_encryption_mode": "basic"},
        format="json",
    )

    assert response.status_code == 400
    assert response.json() == {
        "default_room_encryption_mode": ["Encryption is not enabled on this server."]
    }
    user.refresh_from_db()
    assert user.default_room_encryption_mode == "none"


def test_api_users_update_default_room_encryption_mode_reset_when_disabled(settings):
    """Users should still be able to stop encrypting their rooms by default, and
    to update the rest of their preferences, once encryption is disabled on the
    server."""
    settings.ENCRYPTION_ENABLED = False
    user = factories.UserFactory(default_room_encryption_mode="basic")

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {
            "default_room_encryption_mode": "basic",
            "default_room_access_level": "trusted",
        },
        format="json",
    )

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.default_room_encryption_mode == "basic"
    assert user.default_room_access_level == "trusted"

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {"default_room_encryption_mode": "none"},
        format="json",
    )

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.default_room_encryption_mode == "none"


def test_api_users_update_other_user_default_room_encryption_mode_forbidden(settings):
    """Users should not be able to update someone else's default encryption mode."""
    settings.ENCRYPTION_ENABLED = True
    user = factories.UserFactory()
    other_user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{other_user.id!s}/",
        {"default_room_encryption_mode": "basic"},
        format="json",
    )

    assert response.status_code == 403
    other_user.refresh_from_db()
    assert other_user.default_room_encryption_mode == "none"


def test_api_users_update_default_room_access_level_public_not_allowed(settings):
    """A default the instance forbids should be rejected, as it is on rooms."""
    settings.ALLOW_PUBLIC_ROOMS = False
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {"default_room_access_level": "public"},
        format="json",
    )

    assert response.status_code == 400
    user.refresh_from_db()
    assert user.default_room_access_level is None


@override_settings(ALLOW_PUBLIC_ROOMS=False)
def test_api_users_update_clears_the_default_it_is_given():
    """Patching null clears a stored default the instance forbids."""
    user = factories.UserFactory(default_room_access_level="public")

    client = APIClient()
    client.force_login(user)

    response = client.patch(
        f"/api/v1.0/users/{user.id!s}/",
        {"default_room_access_level": None},
        format="json",
    )

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.default_room_access_level is None
