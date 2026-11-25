"""Unit tests for the settings of the circuit breakers of the LiveKit clusters."""

from unittest import mock

import pytest

from meet.settings import Test


@pytest.mark.parametrize(
    "setting_name",
    ("LIVEKIT_BREAKER_FAILURE_THRESHOLD", "LIVEKIT_BREAKER_OPEN_SECONDS"),
)
def test_livekit_breaker_settings_zero_is_refused(setting_name):
    """A breaker opening before any failure, or opening for no time, would
    refuse every call or none, so 0 stops the settings loading."""
    with mock.patch.object(Test, setting_name, 0):
        with pytest.raises(ValueError, match=f"{setting_name} must be at least 1"):
            Test.post_setup()
