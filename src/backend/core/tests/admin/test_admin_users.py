"""Tests for the user admin class."""

import pytest

from core import factories

pytestmark = pytest.mark.django_db


def test_admin_users_duplicate_email_filter(_client):
    """The filter should keep the users sharing their stored email, grouped by email
    and ordered by creation, but not the users whose email only matches through
    Unicode case folding."""
    first_jim = factories.UserFactory(email="jim@example.com")
    first_ann = factories.UserFactory(email="ann@example.com")
    second_jim = factories.UserFactory(email="JIM@example.com")
    second_ann = factories.UserFactory(email="ann@example.com")
    factories.UserFactory(email="jım@example.com")
    factories.UserFactory(email="bob@example.com")
    factories.UserFactory(email=None)
    factories.UserFactory(email=None)

    response = _client.get("/admin/core/user/?duplicate_email=yes")

    assert response.status_code == 200
    assert [user.pk for user in response.context["cl"].result_list] == [
        first_ann.pk,
        second_ann.pk,
        first_jim.pk,
        second_jim.pk,
    ]


def test_admin_users_last_login(_client):
    """The last login of users should be shown in the list and on the change page."""
    user = factories.UserFactory()

    changelist = _client.get("/admin/core/user/")
    change = _client.get(f"/admin/core/user/{user.pk}/change/")

    assert changelist.status_code == 200
    assert "column-last_login" in changelist.content.decode()
    assert change.status_code == 200
    assert "field-last_login" in change.content.decode()


def test_admin_users_issuer_is_read_only(_client):
    """The issuer of the sub should be shown on the change page, without a field to
    edit it."""
    user = factories.UserFactory(issuer="https://idp.example.com")

    change = _client.get(f"/admin/core/user/{user.pk}/change/")

    assert change.status_code == 200
    content = change.content.decode()
    assert "field-issuer" in content
    assert "https://idp.example.com" in content
    assert 'name="issuer"' not in content
