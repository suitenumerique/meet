"""Unit tests for the Authentication Backends."""

from unittest import mock

from django.core.exceptions import SuspiciousOperation

import pytest
from lasuite.marketing.tasks import create_or_update_contact

from core import models
from core.audit.testing import find_events
from core.authentication.backends import OIDCAuthenticationBackend
from core.factories import UserFactory

pytestmark = pytest.mark.django_db


def test_authentication_getter_existing_user(monkeypatch):
    """
    If an existing user matches, the user should be returned.
    """

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="foo@mail.com")

    def get_userinfo_mocked(*args):
        return {"sub": db_user.sub, "email": "some@mail.com"}

    def get_existing_user(*args):
        return db_user

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)
    monkeypatch.setattr(
        OIDCAuthenticationBackend, "get_existing_user", get_existing_user
    )

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user == db_user


@pytest.mark.parametrize(
    "sub",
    [
        # NUL (U+0000) passes str.isascii() but PostgreSQL text fields
        # cannot store or compare it (DataError)
        "auth0|abc\x00def",
        # lone surrogates cannot be encoded to UTF-8 for the DB lookup
        # (UnicodeEncodeError), which runs before any model validation
        "bad\ud800sub",
        # plainly invalid subs would otherwise escape as ValidationError
        # on user creation, which mozilla-django-oidc does not catch
        "\u00e9milie",
        "a" * 256,
        # ASCII control characters are rejected by policy
        "tab\tsub",
        "del\x7fsub",
    ],
)
def test_authentication_getter_invalid_sub_rejected_cleanly(monkeypatch, sub):
    """
    Subs that can never be persisted should be rejected with
    SuspiciousOperation (turned into a clean authentication failure by
    mozilla-django-oidc) instead of leaking DataError, UnicodeEncodeError
    or ValidationError as a server error.
    """
    klass = OIDCAuthenticationBackend()

    def get_userinfo_mocked(*args):
        return {"sub": sub, "email": "john@example.com"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    with pytest.raises(
        SuspiciousOperation,
        match="User info contained an invalid sub claim",
    ):
        klass.get_or_create_user(access_token="test-token", id_token=None, payload=None)

    assert models.User.objects.exists() is False


def test_authentication_getter_numeric_sub(monkeypatch):
    """
    Some providers serialize the sub as a JSON number. It should keep working
    (CharField coerces it to a string on save) and must not crash the early
    sub checks in get_existing_user.
    """
    klass = OIDCAuthenticationBackend()

    def get_userinfo_mocked(*args):
        return {"sub": 12345, "email": "john@example.com"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user.sub == "12345"
    assert models.User.objects.count() == 1


def test_authentication_getter_new_user_auth0_pipe_sub(monkeypatch):
    """
    A first login with an Auth0-style sub containing a pipe ("provider|user-id")
    should create the user instead of raising a ValidationError.
    Regression test for https://github.com/suitenumerique/meet/issues/[XXX].
    """
    klass = OIDCAuthenticationBackend()

    def get_userinfo_mocked(*args):
        return {"sub": "auth0|644c0bc8f1874ef6d339fb34", "email": "john@example.com"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user.sub == "auth0|644c0bc8f1874ef6d339fb34"
    assert user.email == "john@example.com"
    assert models.User.objects.count() == 1


def test_authentication_getter_existing_user_auth0_pipe_sub(monkeypatch):
    """
    A returning user with an Auth0-style pipe sub should be matched by sub,
    not duplicated or rejected.
    """
    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(sub="auth0|644c0bc8f1874ef6d339fb34")

    def get_userinfo_mocked(*args):
        return {"sub": db_user.sub}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user == db_user
    assert models.User.objects.count() == 1


def test_authentication_getter_new_user_no_email(monkeypatch):
    """
    If no user matches, a user should be created.
    User's info doesn't contain an email, created user's email should be empty.
    """
    klass = OIDCAuthenticationBackend()

    def get_userinfo_mocked(*args):
        return {"sub": "123"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user.sub == "123"
    assert user.email is None
    assert user.has_usable_password() is False
    assert models.User.objects.count() == 1


def test_authentication_getter_new_user_with_email(monkeypatch):
    """
    If no user matches, a user should be created.
    User's info contains an email, created user's email should be filled.
    """
    klass = OIDCAuthenticationBackend()

    email = "meet@example.com"

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user.sub == "123"
    assert user.email == email
    assert user.full_name is None
    assert user.short_name is None
    assert user.has_usable_password() is False
    assert models.User.objects.count() == 1


@pytest.mark.parametrize(
    "issuer", ["https://idp.example.com/api/v2", "http://keycloak:8080/realms/meet"]
)
def test_authentication_getter_new_user_stores_the_issuer(monkeypatch, issuer):
    """A user created at sign-in should hold the issuer of its ID token."""
    klass = OIDCAuthenticationBackend()

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": "meet@example.com"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload={"iss": issuer}
    )

    user.refresh_from_db()
    assert user.sub == "123"
    assert user.issuer == issuer


@pytest.mark.parametrize("former_issuer", [None, "https://former.example.com"])
def test_authentication_getter_existing_user_stores_the_issuer(
    monkeypatch, former_issuer
):
    """A user signing in again should take the issuer of its ID token."""
    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(issuer=former_issuer)

    def get_userinfo_mocked(*args):
        return {"sub": db_user.sub, "email": db_user.email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token",
        id_token=None,
        payload={"iss": "https://idp.example.com"},
    )

    assert user == db_user
    db_user.refresh_from_db()
    assert db_user.issuer == "https://idp.example.com"


def test_authentication_getter_issuer_follows_the_sub(monkeypatch, settings):
    """A user matched by email takes the issuer of the ID token with its sub when
    subs are mutable, and keeps both when they are immutable."""
    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = True
    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(
        sub="old-sub", email="meet@example.com", issuer="https://former.example.com"
    )

    def get_userinfo_mocked(*args):
        return {"sub": "new-sub", "email": "meet@example.com"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    klass.get_or_create_user(
        access_token="test-token",
        id_token=None,
        payload={"iss": "https://idp.example.com"},
    )

    db_user.refresh_from_db()
    assert db_user.sub == "old-sub"
    assert db_user.issuer == "https://former.example.com"

    settings.OIDC_USER_SUB_FIELD_IMMUTABLE = False
    OIDCAuthenticationBackend().get_or_create_user(
        access_token="test-token",
        id_token=None,
        payload={"iss": "https://idp.example.com"},
    )

    db_user.refresh_from_db()
    assert db_user.sub == "new-sub"
    assert db_user.issuer == "https://idp.example.com"


@pytest.mark.parametrize("email", [None, "johndoe@foo.com"])
def test_authentication_getter_new_user_with_names(monkeypatch, email):
    """
    If no user matches, a user should be created.
    User's info contains name-related field, created user's full and short names should be filled,
    whether the email is filled
    """
    klass = OIDCAuthenticationBackend()

    def get_userinfo_mocked(*args):
        return {"sub": "123", "given_name": "John", "usual_name": "Doe", "email": email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user.sub == "123"
    assert user.email == email
    assert user.full_name == "John Doe"
    assert user.short_name == "John"
    assert user.has_usable_password() is False
    assert models.User.objects.count() == 1


def test_models_oidc_user_getter_invalid_token(django_assert_num_queries, monkeypatch):
    """The user's info doesn't contain a sub."""
    klass = OIDCAuthenticationBackend()

    def get_userinfo_mocked(*args):
        return {
            "test": "123",
        }

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    with (
        django_assert_num_queries(0),
        pytest.raises(
            SuspiciousOperation,
            match="Claims verification failed",
        ),
    ):
        klass.get_or_create_user(access_token="test-token", id_token=None, payload=None)

    assert models.User.objects.exists() is False


def test_models_oidc_user_getter_empty_sub(django_assert_num_queries, monkeypatch):
    """The user's info contains a sub, but it's an empty string."""
    klass = OIDCAuthenticationBackend()

    def get_userinfo_mocked(*args):
        return {"test": "123", "sub": ""}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    with (
        django_assert_num_queries(0),
        pytest.raises(
            SuspiciousOperation,
            match="User info contained no recognizable user identification",
        ),
    ):
        klass.get_or_create_user(access_token="test-token", id_token=None, payload=None)

    assert models.User.objects.exists() is False


def test_authentication_get_inactive_user(monkeypatch):
    """Test an exception is raised when attempting to authenticate inactive user."""

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(is_active=False)

    def get_userinfo_mocked(*args):
        return {"sub": db_user.sub}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    with (
        pytest.raises(
            SuspiciousOperation,
            match="User account is disabled",
        ),
    ):
        klass.get_or_create_user(access_token="test-token", id_token=None, payload=None)


def test_finds_user_by_sub(django_assert_num_queries):
    """Should return user when found by sub, and email is matching."""

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="foo@mail.com")

    with django_assert_num_queries(1):
        user = klass.get_existing_user(db_user.sub, db_user.email)

    assert user == db_user


def test_finds_user_when_email_fallback_disabled(django_assert_num_queries, settings):
    """Should refuse a sub that is not found when its email is already used, and email
    fallback is disabled."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = False
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = False

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="foo@mail.com")

    with (
        django_assert_num_queries(3),
        pytest.raises(
            SuspiciousOperation,
            match=(
                "We couldn't find a user with this sub but the email is already "
                "associated with a registered user."
            ),
        ),
    ):
        klass.get_existing_user("wrong-sub", db_user.email)


def test_finds_user_when_email_is_none(django_assert_num_queries, settings):
    """Should not return a user when not found by sub, and email is empty."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True

    klass = OIDCAuthenticationBackend()
    UserFactory(email="foo@mail.com")

    empty_email = ""

    with django_assert_num_queries(1):
        user = klass.get_existing_user("wrong-sub", empty_email)

    assert user is None


def test_finds_user_by_email(django_assert_num_queries, settings):
    """Should return user when found by email, and sub is not matching."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="foo@mail.com")

    with django_assert_num_queries(2):
        user = klass.get_existing_user("wrong-sub", db_user.email)

    assert user == db_user


def test_finds_user_case_insensitive_email(django_assert_num_queries, settings):
    """Should match email ignoring ASCII case when falling back to email."""
    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="foo@mail.com")

    with django_assert_num_queries(2):
        user = klass.get_existing_user("wrong-sub", "FOO@MAIL.COM")

    assert user == db_user


def test_finds_user_multiple_users_same_email(django_assert_num_queries, settings):
    """Should refuse to pick one of several active users sharing the email."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True

    klass = OIDCAuthenticationBackend()
    email = "foo@mail.com"
    UserFactory(email=email)
    UserFactory(email=email)  # Second user with same email

    with (
        django_assert_num_queries(3),
        pytest.raises(
            SuspiciousOperation,
            match="Several active users are associated with this email.",
        ),
    ):
        klass.get_existing_user("wrong-sub", email)


def test_finds_user_whitespace_email(django_assert_num_queries, settings):
    """Should match emails with surrounding whitespace once stripped."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
    settings.OIDC_CREATE_USER = False

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="foo@mail.com")

    with django_assert_num_queries(2):
        user = klass.get_existing_user("wrong-sub", " foo@mail.com ")

    assert user == db_user


@pytest.mark.parametrize("fallback", [True, False])
def test_finds_user_whitespace_only_email(
    django_assert_num_queries, settings, fallback
):
    """Should not look a user up by email when the email is empty once stripped, even
    if a legacy user is stored with an empty email."""

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = fallback
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = False

    klass = OIDCAuthenticationBackend()
    legacy_user = UserFactory()
    models.User.objects.filter(pk=legacy_user.pk).update(email="")

    with django_assert_num_queries(1):
        user = klass.get_existing_user("wrong-sub", "   ")

    assert user is None


def test_authentication_getter_existing_user_via_email_case_insensitive(
    monkeypatch, settings
):
    """
    If an existing user doesn't match the sub but matches the email with another
    ASCII case, the user should be returned and its email should stay normalized.
    """

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="john.doe@example.com")

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": "JOHN.DOE@EXAMPLE.COM"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user == db_user
    db_user.refresh_from_db()
    assert db_user.email == "john.doe@example.com"


@pytest.mark.parametrize(
    "email",
    [
        "dısk@example.com",
        "diſk@example.com",
        "disK@example.com",
    ],
    ids=["dotless-i", "long-s", "kelvin-sign"],
)
@pytest.mark.parametrize("fallback", [True, False])
def test_authentication_getter_existing_user_via_email_non_ascii(
    monkeypatch, settings, fallback, email
):
    """
    If an existing user doesn't match the sub and the email only matches its email
    through Unicode case folding, a new user should be created and the existing user
    should be left untouched.
    """

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = fallback
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = False

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="disk@example.com")
    db_sub = db_user.sub

    def get_userinfo_mocked(*args):
        return {"sub": "other-sub", "email": email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user != db_user
    assert user.sub == "other-sub"
    assert user.email == email
    assert models.User.objects.count() == 2
    db_user.refresh_from_db()
    assert db_user.sub == db_sub
    assert db_user.email == "disk@example.com"


def test_authentication_getter_existing_inactive_user_via_email(monkeypatch, settings):
    """
    If the only user matching the email is inactive, the login should be refused
    instead of creating another user.
    """

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True

    klass = OIDCAuthenticationBackend()
    UserFactory(email="john.doe@example.com", is_active=False)

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": "John.Doe@example.com"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    with pytest.raises(SuspiciousOperation, match="User account is disabled"):
        klass.get_or_create_user(access_token="test-token", id_token=None, payload=None)

    assert models.User.objects.count() == 1


def test_authentication_getter_no_fallback_to_email_no_duplicate(monkeypatch, settings):
    """
    When the email fallback is disabled, an unknown sub whose email is already used,
    in another ASCII case, should be refused instead of creating a second user.
    """

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = False
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = False

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="john.doe@example.com")

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": "JOHN.DOE@EXAMPLE.COM"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    with pytest.raises(
        SuspiciousOperation,
        match=(
            "We couldn't find a user with this sub but the email is already "
            "associated with a registered user."
        ),
    ):
        klass.get_or_create_user(access_token="test-token", id_token=None, payload=None)

    assert models.User.objects.count() == 1
    db_user.refresh_from_db()
    assert db_user.sub != "123"


def test_authentication_getter_no_fallback_to_email_no_duplicate_is_audited(
    audit_events, caplog, monkeypatch, settings
):
    """
    A login refused because its email is already used should log the refused sub, and
    be audited as a conflict with the user holding the email, never naming the email.
    """

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = False
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = False

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="john.doe@example.com")

    def get_userinfo_mocked(*args):
        return {"sub": "new-sub", "email": "JOHN.DOE@EXAMPLE.COM"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    with pytest.raises(SuspiciousOperation):
        klass.get_or_create_user(access_token="test-token", id_token=None, payload=None)

    assert "Email already used, not creating user: new-sub" in caplog.text
    assert "john.doe@example.com" not in caplog.text.lower()

    [provision] = find_events(audit_events, "user.provision")

    assert provision["event"]["outcome"] == "failure"
    assert provision["event"]["reason"] == "conflict"
    assert provision["lasuite"]["actor"] == {"type": "anonymous"}
    assert provision["lasuite"]["auth"] == {"method": "oidc"}
    assert provision["user"] == {
        "target": {"id": str(db_user.pk), "domain": "example.com"}
    }
    assert provision["entity"]["target"]["id"] == str(db_user.pk)
    assert provision["entity"]["target"]["raw"] == {"sub": db_user.sub}
    assert provision["lasuite"]["details"] == {"requested_sub": "new-sub"}
    assert provision["log"]["level"] == "warning"
    assert "john.doe@example.com" not in str(provision).lower()


@pytest.mark.parametrize("fallback", [True, False])
def test_authentication_getter_email_conflict_audits_active_user(
    audit_events, fallback, monkeypatch, settings
):
    """
    A login refused because of its email, with or without the email fallback, should
    be audited against the newest active user holding the email, not a newer inactive
    one.
    """

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = fallback
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = False

    klass = OIDCAuthenticationBackend()
    UserFactory(email="john.doe@example.com")
    active_user = UserFactory(email="john.doe@example.com")
    UserFactory(email="john.doe@example.com", is_active=False)

    def get_userinfo_mocked(*args):
        return {"sub": "new-sub", "email": "john.doe@example.com"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    with pytest.raises(SuspiciousOperation):
        klass.get_or_create_user(access_token="test-token", id_token=None, payload=None)

    [provision] = find_events(audit_events, "user.provision")

    assert provision["event"]["reason"] == "conflict"
    assert provision["user"]["target"]["id"] == str(active_user.pk)
    assert provision["lasuite"]["details"] == {"requested_sub": "new-sub"}
    assert models.User.objects.count() == 3


def test_authentication_getter_no_fallback_to_email_allow_duplicate(
    monkeypatch, settings
):
    """
    When the email fallback is disabled and duplicate emails are allowed, an unknown
    sub whose email is already used should get a new user.
    """

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = False
    settings.OIDC_ALLOW_DUPLICATE_EMAILS = True

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="john.doe@example.com")

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": "JOHN.DOE@EXAMPLE.COM"}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user != db_user
    assert user.sub == "123"
    assert user.email == "john.doe@example.com"
    assert models.User.objects.count() == 2


@pytest.mark.parametrize(
    "email",
    [
        "john.doe@ｅxample.com",  # Fullwidth character in domain
        "john.doe@еxample.com",  # Cyrillic 'е' in domain
        "john.doe@exаmple.com",  # Cyrillic 'а' (a) in domain
    ],
)
def test_authentication_getter_existing_user_email_tricky(email, monkeypatch, settings):
    """Test email matching security against visually similar but non-ASCII domains.

    Validates that emails with Unicode characters that visually resemble ASCII
    (homoglyphs) are treated as distinct from their ASCII counterparts for security,
    per RFC compliance requirements for hostnames.
    """

    settings.OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="john.doe@example.com")

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user(
        access_token="test-token", id_token=None, payload=None
    )

    assert user != db_user


@pytest.mark.parametrize(
    "given_name, usual_name, email",
    [
        ("Jack", "Doe", "john.doe@example.com"),
        ("John", "Duy", "john.doe@example.com"),
        ("John", "Doe", "jack.duy@example.com"),
        ("Jack", "Duy", "jack.duy@example.com"),
    ],
)
def test_authentication_getter_existing_user_change_fields(
    given_name, usual_name, email, django_assert_num_queries, monkeypatch
):
    """It should update the email or name fields on the user when they change."""

    klass = OIDCAuthenticationBackend()
    user = UserFactory(
        full_name="John Doe", short_name="John", email="john.doe@example.com"
    )

    def get_userinfo_mocked(*args):
        return {
            "sub": user.sub,
            "email": email,
            "given_name": given_name,
            "usual_name": usual_name,
        }

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    # One and only one additional update query when a field has changed
    # Note: .save() triggers uniqueness validation queries for unique fields,
    # adding extra SELECT queries before the UPDATE:
    #   - unique=True on 'sub'
    #   - unique=True on 'admin_email'
    #   - partial unique index 'unique_email_when_sub_is_null'
    with django_assert_num_queries(5):
        authenticated_user = klass.get_or_create_user(
            access_token="test-token", id_token=None, payload=None
        )

    assert user == authenticated_user
    user.refresh_from_db()
    assert user.email == email
    assert user.full_name == f"{given_name:s} {usual_name:s}"
    assert user.short_name == given_name


@pytest.mark.parametrize(
    "user_info, expected_name",
    [
        ({"given_name": "John", "family_name": "Doe"}, "John Doe"),
        (
            {"given_name": "John", "middle_name": "M", "family_name": "Doe"},
            "John M Doe",
        ),
        ({"family_name": "Doe"}, "Doe"),
        ({"given_name": "", "family_name": ""}, None),
        ({}, None),
    ],
)
def test_compute_full_name(user_info, expected_name, settings):
    """Test full name computation from OIDC user info fields."""
    settings.OIDC_USERINFO_FULLNAME_FIELDS = [
        "given_name",
        "middle_name",
        "family_name",
    ]
    klass = OIDCAuthenticationBackend()
    assert klass.compute_full_name(user_info) == expected_name


def test_compute_full_name_no_fields(settings):
    """Test full name computation with empty field configuration."""
    settings.OIDC_USERINFO_FULLNAME_FIELDS = []
    klass = OIDCAuthenticationBackend()
    assert klass.compute_full_name({"given_name": "John"}) is None


@pytest.mark.parametrize(
    "claims",
    [
        {"email": "john.doe@example.com"},  # Same data - no change needed
        {"email": ""},  # Empty strings should not override
        {"non_related_field": "foo"},  # Unrelated fields should be ignored
        {},  # Empty claims should not affect user
        {"email": None},  # None values should be ignored
    ],
)
def test_update_user_when_no_update_needed(django_assert_num_queries, claims):
    """Test that user attributes remain unchanged when claims don't require updates."""

    user = UserFactory(
        full_name="John Doe", short_name="John", email="john.doe@example.com"
    )

    klass = OIDCAuthenticationBackend()

    with django_assert_num_queries(0):
        klass.update_user_if_needed(user, claims)

    user.refresh_from_db()

    assert user.email == "john.doe@example.com"


@mock.patch.object(OIDCAuthenticationBackend, "signup_to_marketing_email")
def test_marketing_signup_new_user_enabled(mock_signup, monkeypatch, settings):
    """Test marketing signup for new user with settings enabled."""
    settings.SIGNUP_NEW_USER_TO_MARKETING_EMAIL = True

    klass = OIDCAuthenticationBackend()
    email = "test@example.com"

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user("test-token", None, None)

    assert user.email == email
    mock_signup.assert_called_once_with(email)


@mock.patch.object(OIDCAuthenticationBackend, "signup_to_marketing_email")
def test_marketing_signup_new_user_disabled(mock_signup, monkeypatch, settings):
    """Test no marketing signup for new user with settings disabled."""
    settings.SIGNUP_NEW_USER_TO_MARKETING_EMAIL = False

    klass = OIDCAuthenticationBackend()
    email = "test@example.com"

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user("test-token", None, None)

    assert user.email == email
    mock_signup.assert_not_called()


@mock.patch.object(OIDCAuthenticationBackend, "signup_to_marketing_email")
def test_marketing_signup_new_user_default_disabled(mock_signup, monkeypatch):
    """Test no marketing signup for new user with settings by default disabled."""

    klass = OIDCAuthenticationBackend()
    email = "test@example.com"

    def get_userinfo_mocked(*args):
        return {"sub": "123", "email": email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user("test-token", None, None)

    assert user.email == email
    mock_signup.assert_not_called()


@pytest.mark.parametrize(
    "is_signup_enabled",
    [True, False],
)
@mock.patch.object(OIDCAuthenticationBackend, "signup_to_marketing_email")
def test_marketing_signup_existing_user(
    mock_signup, monkeypatch, settings, is_signup_enabled
):
    """Test no marketing signup for existing user regardless of settings."""

    settings.SIGNUP_NEW_USER_TO_MARKETING_EMAIL = is_signup_enabled

    klass = OIDCAuthenticationBackend()
    db_user = UserFactory(email="test@example.com")

    def get_userinfo_mocked(*args):
        return {"sub": db_user.sub, "email": db_user.email}

    monkeypatch.setattr(OIDCAuthenticationBackend, "get_userinfo", get_userinfo_mocked)

    user = klass.get_or_create_user("test-token", None, None)
    assert user == db_user
    mock_signup.assert_not_called()


@mock.patch.object(create_or_update_contact, "delay")
def test_signup_to_marketing_email_success(mock_create_or_update_contact):
    """Test successful marketing signup."""

    email = "test@example.com"

    # Call the method
    OIDCAuthenticationBackend.signup_to_marketing_email(email)

    # Verify service interaction
    mock_create_or_update_contact.assert_called_once_with(
        email=email, attributes={"VISIO_SOURCE": ["SIGNIN"]}
    )
