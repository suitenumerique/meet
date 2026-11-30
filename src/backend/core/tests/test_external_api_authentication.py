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


def _mock_introspection(sub, **claims):
    responses.add(
        responses.POST,
        INTROSPECTION_ENDPOINT,
        json={
            "iss": OIDC_OP_URL,
            "active": True,
            "sub": sub,
            "scope": "openid lasuite_meet rooms:list",
            "client_id": "app",
            **claims,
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
    """A known sub should be served from the database, without calling the userinfo
    endpoint."""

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
    """A valid token for an inactive user should get 401, without calling the
    userinfo endpoint."""

    user = UserFactory(is_active=False)
    _mock_introspection(user.sub)

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "User inactive or deleted."
    responses.assert_call_count(USERINFO_ENDPOINT, 0)


@responses.activate
@mock.patch("core.authentication.backends.create_or_update_contact")
def test_resource_server_unknown_user_created(mock_contact, settings):
    """An unknown sub should create the user described by the userinfo endpoint, as
    a sign-in would, without the marketing signup."""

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
@pytest.mark.parametrize("claims", [{}, {"email": None}, {"email": ""}])
def test_resource_server_unknown_user_without_email(claims):
    """A userinfo without an email, or with an empty one, should still get its user
    created, without email."""

    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", **claims)

    response = _list_rooms()

    assert response.status_code == 200
    user = User.objects.get(sub="new-sub")
    assert user.email is None
    assert user.full_name is None


@responses.activate
def test_resource_server_unknown_user_without_essential_claim(settings):
    """An unknown sub should get 401, and no user, when its userinfo lacks one of
    the OIDC_USERINFO_ESSENTIAL_CLAIMS."""

    settings.OIDC_USERINFO_ESSENTIAL_CLAIMS = ["email"]

    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", given_name="New")

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert not User.objects.exists()


@responses.activate
@pytest.mark.parametrize(
    "rs_create_user,oidc_create_user,userinfo_calls",
    [(False, True, 0), (True, False, 1), (False, False, 0)],
)
def test_resource_server_unknown_user_not_created(
    settings, rs_create_user, oidc_create_user, userinfo_calls
):
    """An unknown sub should get 401, and no user, unless both OIDC_RS_CREATE_USER
    and OIDC_CREATE_USER are set. Its userinfo is only fetched when
    OIDC_RS_CREATE_USER is set."""

    settings.OIDC_RS_CREATE_USER = rs_create_user
    settings.OIDC_CREATE_USER = oidc_create_user

    _mock_introspection("new-sub")
    _mock_userinfo(sub="new-sub", email="new@example.com")

    response = _list_rooms()

    assert response.status_code == 401
    assert (
        response.data["detail"]
        == "Login failed: No user found for the given access token."
    )
    assert not User.objects.exists()
    responses.assert_call_count(USERINFO_ENDPOINT, userinfo_calls)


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
    resource server and the client of the token."""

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
    assert provision["lasuite"]["actor"] == {"type": "application"}
    assert provision["lasuite"]["auth"] == {"method": "resource_server"}
    assert provision["lasuite"]["application"] == {"client_id": "app"}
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
def test_resource_server_pending_user_takes_the_sub(settings):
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
    an unknown sub should take that sub and drop the issuer of the former one, as
    the resource server stores none."""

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
    assert existing_user.issuer is None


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


@responses.activate
@pytest.mark.parametrize(
    "claims,email,full_name",
    [
        ({}, None, None),
        (
            {"email": "new@example.com", "given_name": "New", "usual_name": "User"},
            "new@example.com",
            "New User",
        ),
    ],
)
def test_resource_server_unknown_user_from_introspection(
    settings, claims, email, full_name
):
    """Without OIDC_RS_FETCH_USERINFO, an unknown sub should get its user created
    from the introspection response, without any userinfo endpoint."""

    settings.OIDC_RS_FETCH_USERINFO = False
    settings.OIDC_OP_USER_ENDPOINT = None

    _mock_introspection("new-sub", **claims)

    response = _list_rooms()

    assert response.status_code == 200
    assert len(responses.calls) == 1
    user = User.objects.get(sub="new-sub")
    assert user.email == email
    assert user.full_name == full_name


@responses.activate
def test_resource_server_from_introspection_email_match(settings):
    """Without OIDC_RS_FETCH_USERINFO, the email of the introspection response
    should match users as the userinfo one does."""

    settings.OIDC_RS_FETCH_USERINFO = False
    settings.OIDC_OP_USER_ENDPOINT = None
    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True

    pending_user = UserFactory(sub=None, email="user@example.com")
    _mock_introspection("new-sub", email="user@example.com")

    response = _list_rooms()

    assert response.status_code == 200
    assert len(responses.calls) == 1
    assert User.objects.count() == 1
    pending_user.refresh_from_db()
    assert pending_user.sub == "new-sub"


@responses.activate
def test_resource_server_from_introspection_without_essential_claim(settings):
    """Without OIDC_RS_FETCH_USERINFO, an unknown sub should get 401, and no user,
    when the introspection response lacks one of the essential claims."""

    settings.OIDC_RS_FETCH_USERINFO = False
    settings.OIDC_OP_USER_ENDPOINT = None
    settings.OIDC_USERINFO_ESSENTIAL_CLAIMS = ["email"]

    _mock_introspection("new-sub", given_name="New")

    response = _list_rooms()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert not User.objects.exists()
