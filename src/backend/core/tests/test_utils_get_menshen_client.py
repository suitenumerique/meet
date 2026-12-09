"""Tests for the client shared by all calls to Menshen."""

# pylint: disable=unused-argument

from core.tests.conftest import MENSHEN_SERVER_URL
from core.utils import get_menshen_client


def test_get_menshen_client(menshen_settings):
    """The client is authenticated as Meet, and its calls are bounded."""
    client = get_menshen_client()

    assert client.config.client_id == "meet"
    assert client.config.client_secret == "meet-secret"
    assert client.config.server_root_url == MENSHEN_SERVER_URL
    assert client.config.requests_timeout == 3.0


def test_get_menshen_client_shared(menshen_settings):
    """All Menshen calls share one client, to reuse its connections."""
    assert get_menshen_client() is get_menshen_client()


def test_get_menshen_client_timeout(menshen_settings, settings):
    """The timeout of Menshen calls is configurable."""
    settings.MENSHEN_TIMEOUT = 10.0

    assert get_menshen_client().config.requests_timeout == 10.0
