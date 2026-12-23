"""Tests for the external API MenshenAuthentication."""

from unittest import mock
from urllib.parse import urlencode

import httpx2
import pytest
import responses
from lasuite.oidc_resource_server.authentication import ResourceServerAuthentication
from rest_framework.test import APIClient

from core.audit.testing import find_events
from core.factories import UserFactory
from core.models import RoleChoices, Room, User
from core.tests.conftest import MENSHEN_SERVER_URL

pytestmark = pytest.mark.django_db

INTROSPECTION_ENDPOINT = f"{MENSHEN_SERVER_URL}/auth/token/introspect/"
# Opaque tokens shorter than 43 characters are refused by the client
TOKEN = "menshen-exchanged-token".ljust(43, "x")


@pytest.fixture(autouse=True)
def menshen_enabled(settings, menshen_settings):  # pylint: disable=unused-argument
    """Enable Menshen authentication."""
    settings.MENSHEN_ENABLED = True


def _introspection(sub, scope="meet:room:create", **overrides):
    return {
        "active": True,
        "sub": sub,
        "email": "user@example.com",
        "scope": scope,
        "aud": "meet",
        "client_id": "menshen",
        **overrides,
    }


def _create_room(token=TOKEN):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client.post("/external-api/v1.0/rooms/", {}, format="json")


def test_menshen_active_token(httpx2_mock):
    """An active token with a mapped scope should create a room owned by the user."""

    user = UserFactory(email="known@example.com", full_name="Known User")

    # Catch and mock external HTTP requests
    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection(user.sub),
        match_content=urlencode({"token": TOKEN}).encode(),
    )

    response = _create_room()

    assert response.status_code == 201
    room = Room.objects.get(id=response.data["id"])
    assert room.get_role(user) == RoleChoices.OWNER
    assert httpx2_mock.get_request().headers["Authorization"].startswith("Basic ")
    user.refresh_from_db()
    assert user.email == "known@example.com"
    assert user.full_name == "Known User"


@mock.patch.object(ResourceServerAuthentication, "authenticate", return_value=None)
def test_menshen_other_token_type_ignored(mock_rs_authenticate, httpx2_mock):
    """A token sent with another scheme than Bearer should not be introspected."""

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {TOKEN}")
    response = client.post("/external-api/v1.0/rooms/", {}, format="json")

    assert response.status_code == 401
    assert not httpx2_mock.get_requests()
    mock_rs_authenticate.assert_called_once()


@mock.patch.object(ResourceServerAuthentication, "authenticate", return_value=None)
def test_menshen_disabled(mock_rs_authenticate, settings, httpx2_mock):
    """Menshen should not be called when disabled."""

    settings.MENSHEN_ENABLED = False

    response = _create_room()

    assert response.status_code == 401
    assert not httpx2_mock.get_requests()
    mock_rs_authenticate.assert_called_once()


@mock.patch.object(ResourceServerAuthentication, "authenticate", return_value=None)
def test_menshen_inactive_token_defers(mock_rs_authenticate, httpx2_mock):
    """An inactive token should defer to the next authentication backend."""

    user = UserFactory()

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection(user.sub, scope="meet:room:create", active=False),
    )

    response = _create_room()

    assert response.status_code == 401
    mock_rs_authenticate.assert_called_once()


@mock.patch.object(ResourceServerAuthentication, "authenticate", return_value=None)
def test_menshen_error_defers(mock_rs_authenticate, httpx2_mock):
    """A Menshen error should defer to the next authentication backend."""

    httpx2_mock.add_response(method="POST", url=INTROSPECTION_ENDPOINT, status_code=500)

    response = _create_room()

    assert response.status_code == 401
    mock_rs_authenticate.assert_called_once()


@mock.patch.object(ResourceServerAuthentication, "authenticate", return_value=None)
def test_menshen_unparsable_response_defers(mock_rs_authenticate, httpx2_mock):
    """A response the client can't parse should defer to the next backend."""

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json={"active": True, "unexpected": "field"},
    )

    response = _create_room()

    assert response.status_code == 401
    mock_rs_authenticate.assert_called_once()


@responses.activate
def test_menshen_resource_server_token(settings, httpx2_mock):
    """End to end: a token issued by the OIDC provider is unknown to Menshen and
    should still authenticate through the resource server."""

    settings.OIDC_OP_INTROSPECTION_ENDPOINT = "https://oidc.example.com/introspect"
    settings.OIDC_OP_URL = "https://oidc.example.com"

    user = UserFactory()
    token = "oidc-access-token".ljust(43, "x")

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json={"active": False},
        match_content=urlencode({"token": token}).encode(),
    )
    # The resource server backend calls the OIDC provider with requests
    responses.add(
        responses.POST,
        "https://oidc.example.com/introspect",
        json={
            "iss": "https://oidc.example.com",
            "active": True,
            "sub": user.sub,
            "scope": "openid lasuite_meet rooms:create",
            "client_id": "app",
        },
    )

    response = _create_room(token)

    assert response.status_code == 201
    room = Room.objects.get(id=response.data["id"])
    assert room.get_role(user) == RoleChoices.OWNER
    assert len(httpx2_mock.get_requests(url=INTROSPECTION_ENDPOINT)) == 1
    responses.assert_call_count("https://oidc.example.com/introspect", 1)


@mock.patch.object(ResourceServerAuthentication, "authenticate", return_value=None)
def test_menshen_token_rejected_defers(mock_rs_authenticate, httpx2_mock, caplog):
    """A token Menshen rejects as malformed should defer to the next backend."""

    httpx2_mock.add_response(method="POST", url=INTROSPECTION_ENDPOINT, status_code=422)

    response = _create_room()

    assert response.status_code == 401
    assert "Menshen introspection failed" not in caplog.text
    mock_rs_authenticate.assert_called_once()


@pytest.mark.parametrize("token", ["short-token", "a" * 42, "a" * 43 + "!"])
@mock.patch.object(ResourceServerAuthentication, "authenticate", return_value=None)
def test_menshen_malformed_token_not_sent(
    mock_rs_authenticate, token, httpx2_mock, caplog
):
    """A token not shaped like a Menshen opaque token should defer to the next backend
    without calling Menshen."""

    response = _create_room(token)

    assert response.status_code == 401
    assert not httpx2_mock.get_requests()
    assert "Menshen introspection failed" not in caplog.text
    mock_rs_authenticate.assert_called_once()


@pytest.mark.parametrize(
    "error",
    [httpx2.ConnectError("Connection refused"), httpx2.ReadTimeout("Timed out")],
)
@mock.patch.object(ResourceServerAuthentication, "authenticate", return_value=None)
def test_menshen_unreachable_defers(mock_rs_authenticate, error, httpx2_mock, caplog):
    """An unreachable Menshen should defer to the next authentication backend."""

    httpx2_mock.add_exception(error)

    response = _create_room()

    assert response.status_code == 401
    assert "Menshen introspection failed" in caplog.text
    mock_rs_authenticate.assert_called_once()


def test_menshen_unmapped_scope(httpx2_mock):
    """Scopes granted for other services or other Meet actions should not grant access."""

    user = UserFactory()

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection(user.sub, scope="drive:item:create meet:room:list"),
    )

    response = _create_room()

    assert response.status_code == 403
    assert "insufficient permissions." in str(response.data).lower()
    assert not Room.objects.exists()


def test_menshen_missing_sub(httpx2_mock):
    """An active token without sub should be rejected."""

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection(None)
    )

    response = _create_room()

    assert response.status_code == 401
    assert "invalid token claims." in str(response.data).lower()


@pytest.mark.parametrize("sub", ["invalid\nsub", "nul\x00sub"])
@pytest.mark.parametrize("menshen_create_user", [True, False])
@pytest.mark.parametrize("oidc_create_user", [True, False])
def test_menshen_invalid_sub(
    settings, menshen_create_user, oidc_create_user, sub, httpx2_mock
):
    """An active token with an invalid sub should be rejected before any lookup,
    without creating a user, whether user creation is allowed or not."""

    settings.MENSHEN_CREATE_USER = menshen_create_user
    settings.OIDC_CREATE_USER = oidc_create_user

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection(sub)
    )

    response = _create_room()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert not User.objects.exists()


def test_menshen_inactive_user(httpx2_mock):
    """An active token for an inactive user should be rejected."""

    user = UserFactory(is_active=False)

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection(user.sub)
    )

    response = _create_room()

    assert response.status_code == 401
    assert response.data["detail"] == "User inactive or deleted."


@mock.patch("core.authentication.backends.create_or_update_contact")
def test_menshen_unknown_user_created(
    mock_contact, audit_events, settings, httpx2_mock
):
    """An unknown sub should create a user with the email Menshen reports."""

    settings.SIGNUP_NEW_USER_TO_MARKETING_EMAIL = True

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection("new-sub")
    )

    response = _create_room()

    assert response.status_code == 201
    user = User.objects.get(sub="new-sub")
    assert user.email == "user@example.com"
    assert user.is_active is True
    assert user.issuer is None
    assert not user.has_usable_password()
    assert user.full_name is None

    mock_contact.delay.assert_not_called()
    [create] = find_events(audit_events, "room.create")
    assert create["user"]["id"] == str(user.pk)


@pytest.mark.parametrize("email", [None, ""])
def test_menshen_unknown_user_created_without_email(email, httpx2_mock):
    """An unknown sub should get an account without email when Menshen reports none."""

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection("new-sub", email=email),
    )

    response = _create_room()

    assert response.status_code == 201
    assert User.objects.get(sub="new-sub").email is None


@pytest.mark.parametrize(
    "essential_claims,email",
    [(["email"], ""), (["email"], None), (["given_name"], "user@example.com")],
)
def test_menshen_unknown_user_without_essential_claim(
    settings, essential_claims, email, httpx2_mock
):
    """An unknown sub should be refused when Menshen does not report one of the
    OIDC_USERINFO_ESSENTIAL_CLAIMS: the email when it has none, and any other
    claim, as it only reports the sub and the email."""

    settings.OIDC_USERINFO_ESSENTIAL_CLAIMS = essential_claims

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection("new-sub", email=email),
    )

    response = _create_room()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert not User.objects.exists()


@pytest.mark.parametrize(
    "menshen_create_user,oidc_create_user",
    [(False, True), (True, False), (False, False)],
)
def test_menshen_unknown_user_not_created(
    settings, menshen_create_user, oidc_create_user, httpx2_mock
):
    """An unknown sub should be rejected unless both MENSHEN_CREATE_USER and
    OIDC_CREATE_USER are set."""

    settings.MENSHEN_CREATE_USER = menshen_create_user
    settings.OIDC_CREATE_USER = oidc_create_user

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection("new-sub")
    )

    response = _create_room()

    assert response.status_code == 401
    assert (
        response.data["detail"]
        == "Login failed: No user found for the given access token."
    )
    assert not User.objects.exists()


def test_menshen_unknown_user_created_with_rs_creation_disabled(settings, httpx2_mock):
    """An unknown sub should get its user created even when OIDC_RS_CREATE_USER is
    unset, as it only applies to the user's OIDC tokens."""

    settings.OIDC_RS_CREATE_USER = False

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection("new-sub")
    )

    response = _create_room()

    assert response.status_code == 201
    assert User.objects.filter(sub="new-sub").exists()


@pytest.mark.parametrize("existing_sub", [None, "other-sub"])
def test_menshen_unknown_user_email_already_used(settings, existing_sub, httpx2_mock):
    """An unknown sub should not create a second account with an email already
    used, by a pending user or a user with another sub, when users are not
    identified by email."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = False

    existing_user = UserFactory(sub=existing_sub, email="user@example.com")

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection("new-sub", email=" User@Example.COM "),
    )

    response = _create_room()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert User.objects.count() == 1
    existing_user.refresh_from_db()
    assert existing_user.sub == existing_sub
    assert not Room.objects.exists()


@pytest.mark.parametrize("existing_sub", [None, "other-sub"])
def test_menshen_unknown_user_email_already_used_allowed(
    settings, existing_sub, httpx2_mock
):
    """An unknown sub should get its own account, even with an email already used,
    when OIDC_ALLOW_DUPLICATE_EMAILS=True."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = False
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = True

    existing_user = UserFactory(sub=existing_sub, email="user@example.com")

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection("new-sub", email=" User@Example.COM "),
    )

    response = _create_room()

    assert response.status_code == 201
    assert User.objects.count() == 2
    user = User.objects.get(sub="new-sub")
    assert user != existing_user
    assert user.email == "user@example.com"
    existing_user.refresh_from_db()
    assert existing_user.sub == existing_sub


def test_menshen_pending_user_takes_the_sub(settings, httpx2_mock):
    """With the email fallback, a pending user holding the email of an unknown sub
    should become its account, even when subs are immutable."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = True

    pending_user = UserFactory(sub=None, email="user@example.com", full_name="Kept")

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection("new-sub", email=" User@Example.COM "),
    )

    response = _create_room()

    assert response.status_code == 201
    assert User.objects.count() == 1
    pending_user.refresh_from_db()
    assert pending_user.sub == "new-sub"
    assert pending_user.full_name == "Kept"
    room = Room.objects.get(id=response.data["id"])
    assert room.get_role(pending_user) == RoleChoices.OWNER


def test_menshen_email_match_replaces_a_mutable_sub(settings, httpx2_mock):
    """With the email fallback and mutable subs, the account holding the email of
    an unknown sub should take that sub and drop the issuer of the former one, as
    Menshen reports none."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = False

    existing_user = UserFactory(
        sub="old-sub", email="user@example.com", issuer="https://former.example.com"
    )

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection("new-sub")
    )

    response = _create_room()

    assert response.status_code == 201
    assert User.objects.count() == 1
    existing_user.refresh_from_db()
    assert existing_user.sub == "new-sub"
    assert existing_user.issuer is None
    room = Room.objects.get(id=response.data["id"])
    assert room.get_role(existing_user) == RoleChoices.OWNER


def test_menshen_email_match_keeps_an_immutable_sub(settings, httpx2_mock):
    """With the email fallback and immutable subs, the account holding the email
    of an unknown sub is not the user of the token: the call should be refused and
    the account left as it was."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = True

    existing_user = UserFactory(sub="old-sub", email="user@example.com")

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection("new-sub")
    )

    response = _create_room()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    assert User.objects.count() == 1
    existing_user.refresh_from_db()
    assert existing_user.sub == "old-sub"
    assert not Room.objects.exists()


def test_menshen_email_match_inactive_user(settings, httpx2_mock):
    """With the email fallback, an unknown sub whose email belongs to an inactive
    account should be refused."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = False

    existing_user = UserFactory(
        sub="old-sub", email="user@example.com", is_active=False
    )

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection("new-sub")
    )

    response = _create_room()

    assert response.status_code == 401
    assert response.data["detail"] == "Login failed"
    existing_user.refresh_from_db()
    assert existing_user.sub == "old-sub"


def test_menshen_is_audited_as_application(audit_events, httpx2_mock):
    """A call with a Menshen token is made by the client Menshen reports, acting for
    the user. Neither the token, nor the jti Menshen derives from an opaque token,
    nor the email ever appear."""

    user = UserFactory(email="user@example.com")

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection(user.sub, email="user@example.com", jti=TOKEN[:50]),
    )

    response = _create_room()

    assert response.status_code == 201
    [event] = find_events(audit_events, "room.create")

    assert event["lasuite"]["actor"] == {"type": "application", "sub": user.sub}
    assert event["lasuite"]["auth"] == {"method": "menshen_token"}
    assert event["lasuite"]["application"] == {"client_id": "menshen"}
    assert event["user"] == {"id": str(user.pk), "domain": "example.com"}
    assert event["entity"]["target"]["id"] == response.data["id"]
    assert not find_events(audit_events, "user.provision")
    assert TOKEN not in str(audit_events)
    assert "user@example.com" not in str(audit_events)


def test_menshen_unknown_user_created_is_audited(audit_events, httpx2_mock):
    """A user created for an unknown sub is provisioned by the client Menshen reports,
    before the call it makes as that user."""

    httpx2_mock.add_response(
        method="POST", url=INTROSPECTION_ENDPOINT, json=_introspection("new-sub")
    )

    response = _create_room()

    assert response.status_code == 201
    user = User.objects.get(sub="new-sub")
    [provision, create] = audit_events

    assert provision["event"]["action"] == "user.provision"
    assert provision["event"]["category"] == ["iam"]
    assert provision["event"]["type"] == ["user", "creation"]
    assert provision["lasuite"]["outcome"] == "success"
    assert provision["lasuite"]["actor"] == {"type": "application"}
    assert provision["lasuite"]["auth"] == {"method": "menshen_token"}
    assert provision["lasuite"]["application"] == {"client_id": "menshen"}
    assert provision["user"] == {
        "target": {"id": str(user.pk), "domain": "example.com"}
    }
    assert provision["entity"]["target"] == {
        "id": str(user.pk),
        "type": ["user"],
        "sub_type": "user",
        "raw": {"sub": "new-sub"},
    }
    assert provision["http"]["request"]["id"] == create["http"]["request"]["id"]
    assert "user@example.com" not in str(provision)

    assert create["event"]["action"] == "room.create"
    assert create["user"]["id"] == str(user.pk)


@pytest.mark.parametrize("fallback", [True, False])
def test_menshen_unknown_user_email_already_used_is_audited(
    audit_events, settings, fallback, httpx2_mock
):
    """A user that is not created because its email is already used is a conflict
    with the newest active holder of the email, recorded with the sub that was
    refused. With the email fallback, that takes several active holders, left from
    before the fallback: nothing in the database prevents them."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = fallback

    existing_user = UserFactory(sub="other-sub", email="user@example.com")
    if fallback:
        existing_user = UserFactory(sub="newest-sub", email="user@example.com")
        UserFactory(sub="another-sub", email="user@example.com", is_active=False)

    httpx2_mock.add_response(
        method="POST",
        url=INTROSPECTION_ENDPOINT,
        json=_introspection("new-sub", email=" User@Example.COM "),
    )

    response = _create_room()

    assert response.status_code == 401

    [provision] = find_events(audit_events, "user.provision")

    assert provision["event"]["outcome"] == "failure"
    assert provision["event"]["reason"] == "conflict"
    assert provision["lasuite"]["outcome"] == "failure"
    assert provision["lasuite"]["actor"] == {"type": "application"}
    assert provision["lasuite"]["auth"] == {"method": "menshen_token"}
    assert provision["lasuite"]["application"] == {"client_id": "menshen"}
    assert provision["user"] == {
        "target": {"id": str(existing_user.pk), "domain": "example.com"}
    }
    assert provision["entity"]["target"]["id"] == str(existing_user.pk)
    assert provision["lasuite"]["details"] == {"requested_sub": "new-sub"}
    assert provision["log"]["level"] == "warning"
    assert "user@example.com" not in str(provision).lower()

    [create] = find_events(audit_events, "room.create")

    assert create["lasuite"]["outcome"] == "denied"
    assert create["event"]["reason"] == "authentication_failed"
