"""Tests for the LOGGING settings."""

import copy
import logging
import logging.config

from django.conf import settings

from meet.settings import Base


def test_settings_logging_menshen_client_never_debug():
    """menshen_client logs tokens at DEBUG: even with the root logger at DEBUG,
    its messages must stay at INFO and above."""

    config = copy.deepcopy(Base.LOGGING)
    config["root"]["level"] = "DEBUG"

    try:
        logging.config.dictConfig(config)
        logger = logging.getLogger("menshen_client.clients")

        assert logging.getLogger().isEnabledFor(logging.DEBUG)
        assert not logger.isEnabledFor(logging.DEBUG)
        assert logger.isEnabledFor(logging.INFO)
    finally:
        # The Test configuration replaces LOGGING: put it back.
        logging.config.dictConfig(settings.LOGGING)
