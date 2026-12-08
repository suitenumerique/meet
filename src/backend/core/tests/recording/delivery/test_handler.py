"""Tests for building the delivery backends declared in the settings."""

# pylint: disable=redefined-outer-name,unused-argument

from django.core.exceptions import ImproperlyConfigured

import pytest

from core.recording.delivery.authentication.base import NoAuthentication
from core.recording.delivery.authentication.token_exchange import (
    TokenExchangeAuthentication,
)
from core.recording.delivery.backends.base import read_secret
from core.recording.delivery.backends.drive import DriveBackend
from core.recording.delivery.backends.email import EmailBackend
from core.recording.delivery.exceptions import DeliveryInvalidBackendError
from core.recording.delivery.handler import DeliveryBackendHandler, delivery_backends
from core.tests.conftest import drive_definition

EMAIL = "core.recording.delivery.backends.email.EmailBackend"


def test_email_always_declared():
    """The email backend needs no declaration, nor authentication."""
    entry = DeliveryBackendHandler({}).get("email")

    assert entry.alias == "email"
    assert isinstance(entry.backend, EmailBackend)
    assert isinstance(entry.authentication, NoAuthentication)
    assert entry.fallback is None


def test_default_is_email():
    """By default, recordings are delivered by email."""
    assert delivery_backends.default().alias == "email"


def test_drive(drive_delivery):
    """Drive is paired with the token exchange, falling back to the email."""
    entry = delivery_backends.default()

    assert entry.alias == "drive"
    assert isinstance(entry.backend, DriveBackend)
    assert isinstance(entry.authentication, TokenExchangeAuthentication)
    assert entry.authentication.audience == "drive"
    assert entry.fallback == "email"
    assert [entry.alias for entry in delivery_backends.chain("drive")] == [
        "drive",
        "email",
    ]


def test_entries_are_kept():
    """A backend is built once per alias."""
    handler = DeliveryBackendHandler({})
    assert handler.get("email") is handler.get("email")


def test_settings_change_rebuilds(settings):
    """Changing the settings, e.g. in a test, rebuilds the backends."""
    first = delivery_backends.get("email")
    settings.RECORDING_DELIVERY_BACKENDS = {}

    assert delivery_backends.get("email") is not first


def test_extra_backend_replaces_a_built_in_one():
    """A declared alias replaces a built-in one."""
    handler = DeliveryBackendHandler(
        {"email": {"BACKEND": "core.recording.delivery.backends.drive.DriveBackend"}}
    )

    with pytest.raises(DeliveryInvalidBackendError, match="Drive requires"):
        handler.get("email")


@pytest.mark.parametrize(
    ("definition", "error"),
    [
        ({}, "has no BACKEND"),
        ({"BACKEND": "acme.NoSuchBackend"}, "Could not import"),
        ({"BACKEND": "core.models.Recording"}, "is not a BaseBackend"),
        ({"BACKEND": EMAIL, "PARAMETERS": {"unknown": 1}}, "Invalid PARAMETERS"),
        (
            {"BACKEND": EMAIL, "AUTHENTICATION": {"BACKEND": EMAIL}},
            "is not a BaseAuthentication",
        ),
        ({"BACKEND": EMAIL, "FALLBACK": "nowhere"}, "no backend is declared"),
    ],
)
def test_invalid_definition(definition, error):
    """An alias that cannot be built says why, and which."""
    handler = DeliveryBackendHandler({"broken": definition})

    with pytest.raises(DeliveryInvalidBackendError, match=f"'broken'.*{error}"):
        handler.get("broken")


def test_unknown_alias():
    """An alias that is not declared cannot be used."""
    with pytest.raises(DeliveryInvalidBackendError, match="No recording delivery"):
        DeliveryBackendHandler({}).get("nowhere")


def test_fallback_loop():
    """Fallbacks cannot loop."""
    handler = DeliveryBackendHandler(
        {
            "first": {"BACKEND": EMAIL, "FALLBACK": "second"},
            "second": {"BACKEND": EMAIL, "FALLBACK": "first"},
        }
    )

    with pytest.raises(DeliveryInvalidBackendError, match="loop back"):
        list(handler.chain("first"))


def test_validate_default_and_fallbacks(settings, drive_delivery):
    """At startup, the default alias and its fallbacks are built."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": {**drive_definition(), "FALLBACK": "nowhere"}
    }

    with pytest.raises(ImproperlyConfigured, match="FALLBACK 'nowhere'"):
        delivery_backends.validate()


@pytest.mark.parametrize("parameter", ["api_base_url", "frontend_base_url"])
def test_validate_drive_parameters(settings, drive_delivery, parameter):
    """Drive does not start without its URLs."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": drive_definition(**{parameter: None})
    }

    with pytest.raises(ImproperlyConfigured, match=f"Drive requires {parameter}"):
        delivery_backends.validate()


def test_validate_drive_menshen(settings, drive_delivery):
    """Drive does not start without Menshen."""
    settings.MENSHEN_CLIENT_SECRET = None

    with pytest.raises(ImproperlyConfigured, match="MENSHEN_CLIENT_SECRET"):
        delivery_backends.validate()


def test_validate_other_aliases_are_not_built(settings):
    """Only the default alias and its fallbacks have to build at startup."""
    settings.RECORDING_DELIVERY_BACKENDS = {
        "drive": drive_definition(api_base_url=None)
    }
    settings.RECORDING_DELIVERY_DEFAULT_BACKEND = "email"

    delivery_backends.validate()


def test_read_secret_from_file(tmp_path, monkeypatch):
    """A secret is read from the file VARIABLE_FILE names first."""
    secret_file = tmp_path / "secret"
    secret_file.write_text("from-file\n")
    monkeypatch.setenv("ACME_SECRET", "from-variable")
    monkeypatch.setenv("ACME_SECRET_FILE", str(secret_file))

    assert read_secret("ACME_SECRET") == "from-file"


def test_read_secret_from_variable(monkeypatch):
    """Without a file, a secret is read from the variable."""
    monkeypatch.setenv("ACME_SECRET", "from-variable")
    monkeypatch.delenv("ACME_SECRET_FILE", raising=False)

    assert read_secret("ACME_SECRET") == "from-variable"


def test_read_secret_missing(monkeypatch):
    """A secret that is not set is None."""
    monkeypatch.delenv("ACME_SECRET", raising=False)
    monkeypatch.delenv("ACME_SECRET_FILE", raising=False)

    assert read_secret("ACME_SECRET") is None
