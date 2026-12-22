"""Tests for the recording admin class."""

from unittest import mock

from django.contrib.auth.models import Permission

import pytest

from core import factories, models
from core.recording.event import notification

pytestmark = pytest.mark.django_db

ACTIONS = ["mark_as_failed_to_stop", "resend_notification"]


def staff_with(*codenames):
    """Create a staff user holding the given permissions on recordings."""
    user = factories.UserFactory(is_staff=True)
    user.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="core", codename__in=codenames
        )
    )
    return user


@pytest.mark.parametrize("action", ACTIONS)
def test_admin_recordings_actions_list_viewer(action, _client):
    """
    Staff who can only view recordings should not run their actions from the
    list.
    """
    recording = factories.RecordingFactory()
    _client.force_login(staff_with("view_recording"))

    with mock.patch.object(
        notification.NotificationService, "notify_external_services"
    ) as notify:
        _client.post(
            "/admin/core/recording/",
            {"action": action, "_selected_action": [str(recording.pk)]},
        )

    recording.refresh_from_db()
    assert recording.status == models.RecordingStatusChoices.INITIATED
    notify.assert_not_called()


@pytest.mark.parametrize("action", ACTIONS)
def test_admin_recordings_actions_page_viewer(action, _client):
    """
    Staff who can only view recordings should not run their actions from a
    recording's page.
    """
    recording = factories.RecordingFactory()
    _client.force_login(staff_with("view_recording"))

    with mock.patch.object(
        notification.NotificationService, "notify_external_services"
    ) as notify:
        _client.post(
            f"/admin/core/recording/{recording.pk}/change/",
            {"CHANGE_FORM-action": action, "_selected_action": [str(recording.pk)]},
        )

    recording.refresh_from_db()
    assert recording.status == models.RecordingStatusChoices.INITIATED
    notify.assert_not_called()


@pytest.mark.parametrize(
    ("action", "status", "notified"),
    [
        ("mark_as_failed_to_stop", models.RecordingStatusChoices.FAILED_TO_STOP, False),
        ("resend_notification", models.RecordingStatusChoices.INITIATED, True),
    ],
)
def test_admin_recordings_actions_page_editor(action, status, notified, _client):
    """
    Staff who can change recordings should run their actions from a recording's
    page.
    """
    recording = factories.RecordingFactory()
    _client.force_login(staff_with("view_recording", "change_recording"))

    with mock.patch.object(
        notification.NotificationService, "notify_external_services"
    ) as notify:
        response = _client.post(
            f"/admin/core/recording/{recording.pk}/change/",
            {"CHANGE_FORM-action": action, "_selected_action": [str(recording.pk)]},
        )

    assert response.status_code == 302
    recording.refresh_from_db()
    assert recording.status == status
    assert notify.called is notified
