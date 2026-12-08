"""Configuration of the core application."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Configuration of the core application."""

    name = "core"

    def ready(self):
        """Refuse to start with a recording delivery that cannot work.

        In `ready()`, not a system check: gunicorn and Celery do not run checks.
        """

        # Importing backends needs the models to be loaded
        from core.recording.delivery.handler import (  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
            delivery_backends,
        )

        delivery_backends.validate()
