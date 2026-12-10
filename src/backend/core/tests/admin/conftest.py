"""Fixtures for admin tests"""

import pytest

from core import factories


@pytest.fixture(autouse=True)
def _client(client):
    """Log a superuser in the client."""
    client.force_login(factories.UserFactory(is_staff=True, is_superuser=True))
    yield client
