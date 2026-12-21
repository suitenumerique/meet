"""Tests for the LOGGING settings."""

import logging

from meet.settings import Base


def test_settings_logging_menshen_client_never_debug():
    """menshen_client logs tokens at DEBUG: its logger must set its own level,
    INFO or above, so that a DEBUG root level does not reach it."""

    level = Base.LOGGING["loggers"]["menshen_client"]["level"]

    assert logging.getLevelNamesMapping()[level] >= logging.INFO
