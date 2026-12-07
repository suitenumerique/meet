"""Test the frontend configuration and the settings validation built from APPS."""

# pylint: disable=unused-argument

import json
from unittest import mock

import pytest
from rest_framework.test import APIClient

from core.tests.apps.conftest import BOARD

from meet.settings import JSONDictValue, Test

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


def test_settings_apps_read_as_json(monkeypatch):
    """An emoji a JSON writer escapes stays one character, not two lone surrogates."""
    app = {**BOARD, "label": "\U0001f3a8 Whiteboard"}
    monkeypatch.setenv("APPS", json.dumps({"board": app}))

    apps = JSONDictValue({}, environ_name="APPS", environ_prefix=None)

    assert apps == {"board": app}


@pytest.mark.parametrize("app_id", ["board", "white_board-2"])
def test_settings_apps_accepted(apps_setting, app_id):
    """A url holding {room} and {key}, under an id of letters, digits, _ and -, loads."""
    with mock.patch.object(Test, "APPS", {app_id: apps_setting["board"]}):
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
        ("/board/#{key}", "absolute http or https"),
        ("board.example.org/#{key}", "absolute http or https"),
        ("javascript:alert(1)//{key}", "absolute http or https"),
        ("https://{room}.board.example.org/#{key}", "only after its host"),
        ("https://{key}@board.example.org/", "only after its host"),
    ],
)
def test_settings_apps_refused(url, message):
    """A url lacking {key}, holding another placeholder, one in its host or not
    absolute, or no url, is refused."""
    app = {"label": "Whiteboard", "icon": "article"}
    if url is not None:
        app["url"] = url

    with mock.patch.object(Test, "APPS", {"board": app}):
        with pytest.raises(ValueError, match=message):
            Test.post_setup()


@pytest.mark.parametrize("app_id", ["board.v2", "board/v2", "board v2", ""])
def test_settings_apps_id_refused(apps_setting, app_id):
    """An app id the apps routes cannot match is refused."""
    with mock.patch.object(Test, "APPS", {app_id: apps_setting["board"]}):
        with pytest.raises(ValueError, match="id may hold only"):
            Test.post_setup()
