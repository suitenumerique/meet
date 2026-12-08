"""Build the delivery backends declared in RECORDING_DELIVERY_BACKENDS.

Each alias pairs a backend with its authentication, and maybe a fallback alias:

    RECORDING_DELIVERY_BACKENDS = {
        "drive": {
            "BACKEND": "core.recording.delivery.backends.drive.DriveBackend",
            "PARAMETERS": {...},
            "AUTHENTICATION": {"BACKEND": "...", "PARAMETERS": {...}},
            "FALLBACK": "email",
        },
    }

The "email" alias is always declared. Entries are built on first use, then
kept: only the default alias and its fallbacks are built at startup.
"""

import logging
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.utils.module_loading import import_string

from core.recording.delivery.authentication.base import (
    BaseAuthentication,
    NoAuthentication,
)
from core.recording.delivery.backends.base import BaseBackend
from core.recording.delivery.exceptions import DeliveryInvalidBackendError

logger = logging.getLogger(__name__)

EMAIL_ALIAS = "email"
BUILT_IN = {
    EMAIL_ALIAS: {"BACKEND": "core.recording.delivery.backends.email.EmailBackend"},
}


@dataclass(frozen=True)
class DeliveryEntry:
    """A declared alias: its backend, its authentication, and its fallback."""

    alias: str
    backend: BaseBackend
    authentication: BaseAuthentication
    fallback: str | None = None


def instantiate(definition: dict, base_class: type, what: str):
    """Import the class of a BACKEND definition, and build it with its PARAMETERS."""

    path = definition.get("BACKEND")
    if not path:
        raise DeliveryInvalidBackendError(f"The {what} has no BACKEND.")

    try:
        klass = import_string(path)
    except ImportError as exc:
        raise DeliveryInvalidBackendError(
            f"Could not import the {what} {path!r}: {exc}"
        ) from exc

    if not (isinstance(klass, type) and issubclass(klass, base_class)):
        raise DeliveryInvalidBackendError(
            f"The {what} {path!r} is not a {base_class.__name__}."
        )

    try:
        return klass(**(definition.get("PARAMETERS") or {}))
    except DeliveryInvalidBackendError as exc:
        raise DeliveryInvalidBackendError(f"{path}: {exc}") from exc
    except (TypeError, ValueError) as exc:
        raise DeliveryInvalidBackendError(
            f"Invalid PARAMETERS of {path}: {exc}"
        ) from exc


class DeliveryBackendHandler:
    """Registry of the delivery backends, keyed by alias, as Django's `storages`."""

    def __init__(self, definitions: dict | None = None):
        self._definitions = definitions
        self._entries: dict[str, DeliveryEntry] = {}

    @property
    def definitions(self) -> dict:
        """The declared aliases: the built-in ones, and the settings'."""
        declared = (
            settings.RECORDING_DELIVERY_BACKENDS
            if self._definitions is None
            else self._definitions
        )
        return {**BUILT_IN, **declared}

    def reset(self) -> None:
        """Forget the entries built, e.g. when the settings change in tests."""
        self._entries = {}

    def get(self, alias: str) -> DeliveryEntry:
        """Return the entry of an alias, building it on first use.

        Raises:
            DeliveryInvalidBackendError: the alias is unknown, or does not build.
        """

        if alias not in self._entries:
            self._entries[alias] = self._build(alias)
        return self._entries[alias]

    def default(self) -> DeliveryEntry:
        """Return the entry of RECORDING_DELIVERY_DEFAULT_BACKEND."""
        return self.get(settings.RECORDING_DELIVERY_DEFAULT_BACKEND)

    def chain(self, alias: str):
        """Yield the entry of an alias, then of its fallbacks, in order."""

        seen = set()
        while alias:
            if alias in seen:
                raise DeliveryInvalidBackendError(
                    f"The fallbacks of {alias!r} loop back to it."
                )
            seen.add(alias)
            entry = self.get(alias)
            yield entry
            alias = entry.fallback

    def validate(self) -> None:
        """Build the default alias and its fallbacks, at startup.

        Raises:
            ImproperlyConfigured: one of them does not build.
        """

        try:
            for _entry in self.chain(settings.RECORDING_DELIVERY_DEFAULT_BACKEND):
                pass
        except DeliveryInvalidBackendError as exc:
            raise ImproperlyConfigured(
                f"Recording delivery is misconfigured: {exc}"
            ) from exc

    def _build(self, alias: str) -> DeliveryEntry:
        try:
            definition = self.definitions[alias]
        except KeyError as exc:
            raise DeliveryInvalidBackendError(
                f"No recording delivery backend is declared as {alias!r}."
            ) from exc

        try:
            backend = instantiate(definition, BaseBackend, "backend")
            authentication = (
                instantiate(
                    definition["AUTHENTICATION"], BaseAuthentication, "authentication"
                )
                if definition.get("AUTHENTICATION")
                else NoAuthentication()
            )
        except DeliveryInvalidBackendError as exc:
            raise DeliveryInvalidBackendError(f"{alias!r}: {exc}") from exc

        fallback = definition.get("FALLBACK") or None
        if fallback is not None and fallback not in self.definitions:
            raise DeliveryInvalidBackendError(
                f"{alias!r}: no backend is declared as its FALLBACK {fallback!r}."
            )

        return DeliveryEntry(alias, backend, authentication, fallback)


delivery_backends = DeliveryBackendHandler()


@receiver(setting_changed)
def reset_delivery_backends(*, setting, **kwargs):
    """Rebuild the backends when the settings they are built from change."""
    if setting.startswith("RECORDING_DELIVERY_") or setting in {
        "MENSHEN_SERVER_URL",
        "MENSHEN_CLIENT_ID",
        "MENSHEN_CLIENT_SECRET",
        "OIDC_STORE_REFRESH_TOKEN_KEY",
    }:
        delivery_backends.reset()
