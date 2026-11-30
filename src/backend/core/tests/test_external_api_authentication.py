"""Tests for the users of resource server tokens on the external API."""

from unittest import mock

import pytest
import responses
from rest_framework.test import APIClient

from core.audit.testing import find_events
from core.factories import UserFactory
from core.models import User

pytestmark = pytest.mark.django_db

OIDC_OP_URL = "https://oidc.example.com"
INTROSPECTION_ENDPOINT = f"{OIDC_OP_URL}/introspect"
USERINFO_ENDPOINT = f"{OIDC_OP_URL}/userinfo"
TOKEN = "rs-token"


@pytest.fixture(autouse=True)
def oidc_settings(settings):
    """Point the resource server and the user creation backend to a fake provider."""
    settings.OIDC_OP_URL = OIDC_OP_URL
    settings.OIDC_OP_INTROSPECTION_ENDPOINT = INTROSPECTION_ENDPOINT
    settings.OIDC_OP_USER_ENDPOINT = USERINFO_ENDPOINT
    settings.OIDC_OP_USER_ENDPOINT_FORMAT = "AUTO"
    settings.OIDC_OP_JWKS_ENDPOINT = f"{OIDC_OP_URL}/jwks"


def _mock_introspection(sub):
    responses.add(
        responses.POST,
        INTROSPECTION_ENDPOINT,
        json={
            "iss": OIDC_OP_URL,
            "active": True,
            "sub": sub,
            "scope": "openid lasuite_meet rooms:list",
            "client_id": "app",
        },
    )


def _mock_userinfo(**claims):
    responses.add(responses.GET, USERINFO_ENDPOINT, json=claims)


def _list_rooms():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
    return client.get("/external-api/v1.0/rooms/")


@responses.activate
def test_resource_server_known_user():
    """A known sub should be served without asking the provider who the user is."""

    user = UserFactory(email="known@example.com", full_name="Known User")
    _mock_introspection(user.sub)

    response = _list_rooms()

    assert response.status_code == 200
    responses.assert_call_count(USERINFO_ENDPOINT, 0)
    user.refresh_from_db()
    assert user.email == "known@example.com"
    assert user.full_name == "Known User"


@responses.activate
def test_resource_server_inactive_user():
    """A valid token for an inactive user should get 401."""

    user = UserFactory(is_active=False)
    _mock_introspection(user.sub)

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "User inactive or deleted."
    responses.assert_call_count(USERINFO_ENDPOINT, 0)


@responses.activate
@mock.patch("core.authentication.backends.create_or_update_contact")
def test_resource_server_unknown_user_created(mock_contact, audit_events, settings):
    """An unknown sub should create the user the provider describes, as a sign-in
    would, without the marketing signup"""

    settings.SIGNUP_NEW_USER_TO_MARKETING_EMAIL = True

    _mock_introspection("new-sub")
    _mock_userinfo(
        sub="new-sub",
        email="New.User@Example.com",
        given_name="New",
        usual_name="User",
    )

    response = _list_rooms()

    assert response.status_code == 200
    user = User.objects.get(sub="new-sub")
    assert user.email == "new.user@example.com"
    assert user.full_name == "New User"
    assert user.short_name == "New"
    assert user.is_active is True
    assert user.issuer is None
    assert not user.has_usable_password()

    userinfo_request = responses.calls[1].request
    assert userinfo_request.url == USERINFO_ENDPOINT
    assert userinfo_request.headers["Authorization"] == f"Bearer {TOKEN}"

    mock_contact.delay.assert_not_called()


@responses.activate
def test_resource_server_unknown_user_without_email():
    """A provider that discloses no email should still get its user created."""

    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub")

    response = _list_rooms()

    assert response.status_code == 200
    user = User.objects.get(sub="new-sub")
    assert user.email is None
    assert user.full_name is None


@responses.activate
def test_resource_server_unknown_user_creation_disabled(settings):
    """An unknown sub should get 401, without any call for its userinfo, when
    OIDC_RS_CREATE_USER is unset."""

    settings.OIDC_RS_CREATE_USER = False

    _mock_introspection("new-sub")

    response = _list_rooms()

    assert response.status_code == 401
    assert (
        response.data["detail"]
        == "Login failed: No user found for the given access token."
    )
    assert not User.objects.exists()
    responses.assert_call_count(USERINFO_ENDPOINT, 0)


@responses.activate
def test_resource_server_unknown_user_oidc_creation_disabled(settings):
    """An unknown sub should get 401 when OIDC_CREATE_USER is unset, even with
    OIDC_RS_CREATE_USER set."""

    settings.OIDC_RS_CREATE_USER = True
    settings.OIDC_CREATE_USER = False

    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", email="new@example.com")

    response = _list_rooms()

    assert response.status_code == 401
    assert (
        response.data["detail"]
        == "Login failed: No user found for the given access token."
    )
    assert not User.objects.exists()


@responses.activate
@pytest.mark.parametrize("status", [401, 403, 500])
def test_resource_server_userinfo_refused(status):
    """An unknown sub should get 401, and no account, when the provider does not
    answer the userinfo request made with the token."""

    _mock_introspection("new-sub")
    responses.add(responses.GET, USERINFO_ENDPOINT, status=status)

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert not User.objects.exists()


@responses.activate
def test_resource_server_userinfo_of_another_user():
    """A userinfo about another sub than the introspected one should be refused."""

    _mock_introspection("new-sub")
    _mock_userinfo(sub="other-sub", email="other@example.com")

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert not User.objects.exists()


@responses.activate
def test_resource_server_unknown_user_email_already_used(audit_events, settings):
    """An unknown sub whose email belongs to another account should be refused
    when users are not identified by email, and audited as a conflict of the
    resource server."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = False

    existing_user = UserFactory(sub="other-sub", email="user@example.com")
    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", email=" User@Example.COM ")

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert User.objects.count() == 1
    existing_user.refresh_from_db()
    assert existing_user.sub == "other-sub"

    [provision] = find_events(audit_events, "user.provision")

    assert provision["event"]["outcome"] == "failure"
    assert provision["event"]["reason"] == "conflict"
    assert provision["lasuite"]["actor"] == {"type": "anonymous"}
    assert provision["lasuite"]["auth"] == {"method": "resource_server"}
    assert provision["entity"]["target"]["id"] == str(existing_user.pk)
    assert provision["lasuite"]["details"] == {"requested_sub": "new-sub"}


@responses.activate
def test_resource_server_unknown_user_email_already_used_allowed(settings):
    """An unknown sub should get its own account, even with an email already used,
    when OIDC_ALLOW_DUPLICATE_EMAILS is set."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = False
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = True

    existing_user = UserFactory(sub="other-sub", email="user@example.com")
    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", email="user@example.com")

    response = _list_rooms()

    assert response.status_code == 200
    assert User.objects.count() == 2
    assert User.objects.get(sub="new-sub") != existing_user


@responses.activate
def test_resource_server_pending_user_takes_the_sub(audit_events, settings):
    """With the email fallback, a pending user holding the email of an unknown sub
    should become its account, even when subs are immutable."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = True

    pending_user = UserFactory(sub=None, email="user@example.com")
    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", email="User@Example.com", given_name="New")

    response = _list_rooms()

    assert response.status_code == 200
    assert User.objects.count() == 1
    pending_user.refresh_from_db()
    assert pending_user.sub == "new-sub"
    assert pending_user.short_name == "New"


@responses.activate
def test_resource_server_email_match_replaces_a_mutable_sub(settings):
    """With the email fallback and mutable subs, the account holding the email of
    an unknown sub should take that sub, and keep the issuer it had: the token does
    not tell who issued its sub."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = False

    existing_user = UserFactory(
        sub="old-sub", email="user@example.com", issuer="https://former.example.com"
    )
    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", email="user@example.com")

    response = _list_rooms()

    assert response.status_code == 200
    assert User.objects.count() == 1
    existing_user.refresh_from_db()
    assert existing_user.sub == "new-sub"
    assert existing_user.issuer == "https://former.example.com"


@responses.activate
def test_resource_server_email_match_keeps_an_immutable_sub(settings):
    """With the email fallback and immutable subs, the account holding the email
    of an unknown sub is not the user of the token: the call should be refused and
    the account left as it was."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = True

    existing_user = UserFactory(
        sub="old-sub", email="user@example.com", short_name="Old"
    )
    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", email="user@example.com", given_name="New")

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert User.objects.count() == 1
    existing_user.refresh_from_db()
    assert existing_user.sub == "old-sub"
    assert existing_user.short_name == "Old"


@responses.activate
def test_resource_server_email_match_inactive_user(settings):
    """With the email fallback, an unknown sub whose email belongs to an inactive
    account should be refused."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = False

    existing_user = UserFactory(
        sub="old-sub", email="user@example.com", is_active=False
    )
    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", email="user@example.com")

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    existing_user.refresh_from_db()
    assert existing_user.sub == "old-sub"
