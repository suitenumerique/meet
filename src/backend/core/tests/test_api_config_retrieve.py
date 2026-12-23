"""Test the LiveKit reconnection settings exposed by the config endpoint."""

import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


def test_api_config_retrieve_livekit_reconnect_defaults():
    """Without any override, the frontend gets the default backoff."""
    response = APIClient().get("/api/v1.0/config/")

    assert response.status_code == 200
    assert response.json()["livekit"]["reconnect"] == {
        "backoff_enabled": True,
        "base_delay_ms": 1000,
        "max_delay_ms": 10000,
        "give_up_after_ms": 180000,
        "backoff_reset_ms": 120000,
    }


def test_api_config_retrieve_livekit_reconnect_settings(settings):
    """Each reconnection setting reaches the frontend unchanged."""
    settings.LIVEKIT_RECONNECT_BACKOFF_ENABLED = False
    settings.LIVEKIT_RECONNECT_BASE_DELAY_MS = 500
    settings.LIVEKIT_RECONNECT_MAX_DELAY_MS = 30000
    settings.LIVEKIT_RECONNECT_GIVE_UP_AFTER_MS = 600000
    settings.LIVEKIT_RECONNECT_BACKOFF_RESET_MS = 60000

    response = APIClient().get("/api/v1.0/config/")

    assert response.status_code == 200
    assert response.json()["livekit"]["reconnect"] == {
        "backoff_enabled": False,
        "base_delay_ms": 500,
        "max_delay_ms": 30000,
        "give_up_after_ms": 600000,
        "backoff_reset_ms": 60000,
    }


@pytest.mark.parametrize("is_enabled", [True, False])
def test_api_config_retrieve_encryption(settings, is_enabled):
    """The frontend should know whether rooms can be encrypted."""
    settings.ENCRYPTION_ENABLED = is_enabled

    response = APIClient().get("/api/v1.0/config/")

    assert response.status_code == 200
    assert response.json()["encryption"] == {"is_enabled": is_enabled}


def test_api_config_retrieve_languages_defaults():
    """Without any override, the frontend gets the default languages."""
    response = APIClient().get("/api/v1.0/config/")

    assert response.status_code == 200
    content = response.json()
    assert content["LANGUAGE_CODE"] == "en-us"
    assert content["LANGUAGES"] == [
        ["en-us", "English"],
        ["fr-fr", "French"],
        ["nl-nl", "Dutch"],
        ["de-de", "German"],
        ["es-es", "Spanish"],
        ["pt-br", "Portuguese"],
    ]


def test_api_config_retrieve_languages_settings(settings):
    """The frontend should get the languages of the instance, in their order."""
    settings.LANGUAGE_CODE = "fr-fr"
    settings.LANGUAGES = (("fr-fr", "French"), ("en-us", "English"))

    response = APIClient().get("/api/v1.0/config/")

    assert response.status_code == 200
    content = response.json()
    assert content["LANGUAGE_CODE"] == "fr-fr"
    assert content["LANGUAGES"] == [["fr-fr", "French"], ["en-us", "English"]]
