"""Test the frontend configuration and the settings validation built from APPS."""

# pylint: disable=unused-argument

from unittest import mock

import pytest
from rest_framework.test import APIClient

from meet.settings import Test

pytestmark = pytest.mark.django_db


def test_api_config_apps_hides_url(apps_setting):
    """The frontend gets each app's id, label and icon, never its link pattern."""
    response = APIClient().get("/api/v1.0/config/")

    assert response.status_code == 200
    assert response.json()["apps"] == [
        {"id": "board", "label": "Whiteboard", "icon": "article"},
        {"id": "notes", "label": "Whiteboard", "icon": "article"},
    ]


def test_api_config_apps_default():
    """With no app listed, the frontend gets an empty list."""
    response = APIClient().get("/api/v1.0/config/")

    assert response.json()["apps"] == []


def test_settings_apps_accepted(apps_setting):
    """Urls holding {room} and {key} load."""
    with mock.patch.object(Test, "APPS", apps_setting):
        Test.post_setup()


@pytest.mark.parametrize(
    "url, message",
    [
        ("https://board.example.org/#room={room}", "must hold"),
        (
            "https://board.example.org/#{room},{key},{name}",
            "unknown placeholders: name",
        ),
        (None, "APPS is malformed"),
    ],
)
def test_settings_apps_refused(url, message):
    """A url lacking {key} or holding another placeholder, or no url, is refused."""
    app = {"label": "Whiteboard", "icon": "article"}
    if url is not None:
        app["url"] = url

    with mock.patch.object(Test, "APPS", {"board": app}):
        with pytest.raises(ValueError, match=message):
            Test.post_setup()


def test_settings_apps_id_with_dash_and_underscore_accepted(apps_setting):
    """An app id of letters, digits, _ and - loads."""
    with mock.patch.object(Test, "APPS", {"white_board-2": apps_setting["board"]}):
        Test.post_setup()


@pytest.mark.parametrize("app_id", ["board.v2", "board/v2", "board v2", ""])
def test_settings_apps_id_refused(apps_setting, app_id):
    """An app id the apps routes cannot match is refused."""
    with mock.patch.object(Test, "APPS", {app_id: apps_setting["board"]}):
        with pytest.raises(ValueError, match="id may hold only"):
            Test.post_setup()
