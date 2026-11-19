"""
Test utils functions
"""

# pylint: disable=W0621
import asyncio
import contextlib
import json
import socket
import threading
import time
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import AnonymousUser

import aiohttp
import jwt
import pytest
from asgiref.sync import async_to_sync
from livekit.api import (  # pylint: disable=no-name-in-module
    DeleteRoomRequest,
    TwirpError,
)

from core.factories import UserFactory
from core.livekit.clusters import get_default_livekit_cluster, get_livekit_cluster
from core.models import Placement
from core.services.participants_management import (
    ParticipantsManagement,
    ParticipantsManagementException,
)
from core.services.room_management import RoomManagement, RoomManagementException
from core.services.sip_management import SIPException, SIPManagement
from core.tests.utils import livekit_cluster_entry
from core.utils import (
    NotificationError,
    create_livekit_client,
    generate_livekit_config,
    generate_token,
    get_publish_sources,
    normalize_email,
    notify_participants,
)

pytestmark = pytest.mark.django_db


def decode_token(token: str) -> dict:
    """Decode a LiveKit JWT access token for inspection."""
    return jwt.decode(
        token,
        settings.LIVEKIT_CONFIGURATION["api_secret"],
        algorithms=["HS256"],
    )


@pytest.fixture
def two_clusters(settings):
    """Register the Paris and Lyon LiveKit clusters, Paris being the default.

    Django calls each of them on an API URL apart from the one browsers use.
    """
    settings.LIVEKIT_CLUSTERS = json.dumps(
        [
            livekit_cluster_entry("paris", api_url="http://livekit.paris.svc:7880"),
            livekit_cluster_entry("lyon", api_url="http://livekit.lyon.svc:7880"),
        ]
    )


def test_generate_token_authenticated_uses_full_name():
    """The token's display name should default to the user's full name."""
    user = UserFactory(full_name="Jane Doe")

    token = generate_token(room="my-room", user=user)

    claims = decode_token(token)
    assert claims["name"] == "Jane Doe"
    assert claims["sub"] == str(user.sub)


def test_generate_token_authenticated_fallback_user_representation():
    """
    When the user has no full name, the token's display name should fall back
    to the user's string representation.
    """
    user = UserFactory(full_name=None)

    token = generate_token(room="my-room", user=user)

    claims = decode_token(token)
    assert claims["name"] == str(user)


def test_generate_token_explicit_username_overrides_default():
    """An explicitly provided username should take precedence over the full name."""
    user = UserFactory(full_name="Jane Doe")

    token = generate_token(room="my-room", user=user, username="Custom Name")

    claims = decode_token(token)
    assert claims["name"] == "Custom Name"


def test_authenticated_username_ignored_when_editing_disabled(settings):
    """With editing disabled, an authenticated user's username is ignored."""
    settings.AUTHENTICATED_PARTICIPANTS_CAN_EDIT_DISPLAY_NAME = False
    user = UserFactory(full_name="Jane Doe")
    token = generate_token(room="my-room", user=user, username="Custom Name")
    claims = decode_token(token)
    assert claims["name"] == "Jane Doe"


def test_authenticated_default_name_unaffected_when_editing_disabled(settings):
    """Disabling editing doesn't disturb the default full-name path."""
    settings.AUTHENTICATED_PARTICIPANTS_CAN_EDIT_DISPLAY_NAME = False
    user = UserFactory(full_name="Jane Doe")
    token = generate_token(room="my-room", user=user)
    claims = decode_token(token)
    assert claims["name"] == "Jane Doe"


def test_anonymous_uses_username_when_provided():
    """An anonymous user's provided username is used as the display name."""
    token = generate_token(room="my-room", user=AnonymousUser(), username="Guest42")
    claims = decode_token(token)
    assert claims["name"] == "Guest42"


def test_anonymous_username_used_even_when_editing_disabled(settings):
    """The setting governs authenticated users only; anonymous can still set a name."""
    settings.AUTHENTICATED_PARTICIPANTS_CAN_EDIT_DISPLAY_NAME = False
    token = generate_token(room="my-room", user=AnonymousUser(), username="Guest42")
    claims = decode_token(token)
    assert claims["name"] == "Guest42"


def test_anonymous_falls_back_to_anonymous_label():
    """With no username, an anonymous user is labelled 'Anonymous'."""
    token = generate_token(room="my-room", user=AnonymousUser())
    claims = decode_token(token)
    assert claims["name"] == "Anonymous"


@pytest.mark.parametrize("role", ["owner", "administrator"])
def test_get_publish_sources_privileged_roles_ignore_room_sources(role, settings):
    """Owners and administrators can publish every default source."""
    settings.LIVEKIT_DEFAULT_SOURCES = ["camera", "microphone"]

    assert get_publish_sources(role, ["camera"]) == ["camera", "microphone"]
    assert get_publish_sources(role, []) == ["camera", "microphone"]


@pytest.mark.parametrize("role", ["member", None])
def test_get_publish_sources_other_roles_follow_room_sources(role, settings):
    """Other participants can only publish the sources the room allows."""
    settings.LIVEKIT_DEFAULT_SOURCES = ["camera", "microphone"]

    assert get_publish_sources(role, ["camera"]) == ["camera"]
    assert get_publish_sources(role, []) == []


@pytest.mark.parametrize("role", ["owner", "administrator", "member", None])
def test_get_publish_sources_defaults_without_room_sources(role, settings):
    """Everyone can publish the default sources when the room restricts nothing."""
    settings.LIVEKIT_DEFAULT_SOURCES = ["camera", "microphone"]

    assert get_publish_sources(role) == ["camera", "microphone"]
    assert get_publish_sources(role, None) == ["camera", "microphone"]


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("owner", ["camera", "microphone"]),
        ("administrator", ["camera", "microphone"]),
        ("member", ["camera"]),
        (None, ["camera"]),
    ],
)
def test_generate_token_publish_sources_depend_on_role(role, expected, settings):
    """The token carries the sources the role is allowed to publish."""
    settings.LIVEKIT_DEFAULT_SOURCES = ["camera", "microphone"]

    token = generate_token(
        room="my-room", user=UserFactory(), sources=["camera"], role=role
    )

    assert decode_token(token)["video"]["canPublishSources"] == expected


@pytest.mark.parametrize("encryption_mode", ["none", "basic"])
def test_generate_token_advertises_encryption_mode(encryption_mode):
    """
    The token should set the encryption mode in the metadata of the room it
    creates, whichever the mode, so that clients never have to guess it.
    """
    token = generate_token(
        room="my-room", user=UserFactory(), encryption_mode=encryption_mode
    )

    room_config = decode_token(token)["roomConfig"]
    assert json.loads(room_config["metadata"]) == {"encryption_mode": encryption_mode}


def test_generate_token_without_encryption_mode():
    """A token given no encryption mode should not configure the room it creates."""
    token = generate_token(room="my-room", user=UserFactory())

    assert "roomConfig" not in decode_token(token)


@mock.patch("core.utils.generate_token", return_value="test-token")
def test_generate_livekit_config_forwards_encryption_mode(mock_generate_token):
    """The LiveKit configuration should carry a token made for the room's
    encryption mode."""
    user = UserFactory()

    config = generate_livekit_config(
        room_id="my-room",
        user=user,
        username="Jane",
        encryption_mode="basic",
        cluster=get_default_livekit_cluster(),
        room_sid="RM_live",
    )

    assert config["token"] == "test-token"
    assert mock_generate_token.call_args.kwargs["encryption_mode"] == "basic"


@pytest.mark.usefixtures("two_clusters")
@pytest.mark.parametrize(
    ("name", "expected"), [(None, "paris"), ("paris", "paris"), ("lyon", "lyon")]
)
def test_generate_token_cluster(name, expected):
    """A token is signed with the API key and secret of its cluster.

    It is for the default cluster when none is given.
    """
    cluster = get_livekit_cluster(name) if name else None
    expected_cluster = get_livekit_cluster(expected)

    token = generate_token(room="my-room", user=AnonymousUser(), cluster=cluster)

    claims = jwt.decode(token, expected_cluster.api_secret, algorithms=["HS256"])
    assert claims["iss"] == expected_cluster.api_key


@pytest.mark.usefixtures("two_clusters")
@pytest.mark.parametrize("name", ["paris", "lyon"])
def test_generate_livekit_config_cluster(name):
    """Browsers get the URL of the cluster, the SID of the LiveKit room live
    there and a token signed for it."""
    cluster = get_livekit_cluster(name)

    config = generate_livekit_config(
        room_id="my-room",
        user=AnonymousUser(),
        username="Guest42",
        cluster=cluster,
        room_sid="RM_live",
    )

    assert config["url"] == cluster.url
    assert config["room"] == "my-room"
    assert config["room_sid"] == "RM_live"
    claims = jwt.decode(config["token"], cluster.api_secret, algorithms=["HS256"])
    assert claims["iss"] == cluster.api_key
    assert claims["video"]["room"] == "my-room"


def test_generate_livekit_config_without_cluster():
    """No credentials are built without the cluster the LiveKit room is placed on."""
    arguments = {
        "room_id": "my-room",
        "user": AnonymousUser(),
        "username": "Guest42",
        "room_sid": "RM_live",
    }

    with pytest.raises(TypeError, match="cluster"):
        generate_livekit_config(**arguments)


def test_generate_livekit_config_without_room_sid():
    """No credentials are built without the SID of the LiveKit room."""
    arguments = {
        "room_id": "my-room",
        "user": AnonymousUser(),
        "username": "Guest42",
        "cluster": get_default_livekit_cluster(),
    }

    with pytest.raises(TypeError, match="room_sid"):
        generate_livekit_config(**arguments)


@pytest.fixture
def fake_livekit(request):
    """A LiveKit address that takes the connection, sends `request.param`, then waits."""
    server = socket.create_server(("127.0.0.1", 0))
    held = []

    def accept():
        while True:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            held.append(connection)
            connection.sendall(request.param)

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{server.getsockname()[1]:d}"
    server.close()
    for connection in held:
        connection.close()


@pytest.mark.parametrize(
    "fake_livekit",
    [b"", b"HTTP/1.1 200 OK\r\nContent-Length: 64\r\n\r\n"],
    ids=["no answer", "answer cut short"],
    indirect=True,
)
def test_create_livekit_client_gives_up_on_a_quiet_livekit(fake_livekit, settings):
    """A LiveKit that stops answering fails the call after the timeout."""
    settings.LIVEKIT_CONFIGURATION = {
        **settings.LIVEKIT_CONFIGURATION,
        "url": fake_livekit,
    }
    settings.LIVEKIT_API_TIMEOUT_SECONDS = 1

    raised = []

    def delete_room():
        try:
            RoomManagement.delete_room("room-abc")
        except RoomManagementException as error:
            raised.append(error)

    # A thread, so a call that never gives up fails the test rather than hangs it.
    call = threading.Thread(target=delete_room, daemon=True)
    call.start()
    call.join(5)

    assert not call.is_alive()
    assert len(raised) == 1
    assert isinstance(raised[0].__cause__, TimeoutError)


@pytest.mark.parametrize(
    "fake_livekit",
    [b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"],
    ids=["answer"],
    indirect=True,
)
def test_create_livekit_client_lets_an_answer_through(fake_livekit, settings):
    """A LiveKit that answers within the timeout is not cut off."""
    settings.LIVEKIT_CONFIGURATION = {
        **settings.LIVEKIT_CONFIGURATION,
        "url": fake_livekit,
    }
    settings.LIVEKIT_API_TIMEOUT_SECONDS = 1

    RoomManagement.delete_room("room-abc")


@pytest.fixture
def slow_livekit():
    """A LiveKit address that answers every call half a second after it is made."""
    server = socket.create_server(("127.0.0.1", 0))
    held = []

    def answer_later(connection):
        time.sleep(0.5)
        with contextlib.suppress(OSError):
            connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")

    def accept():
        while True:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            held.append(connection)
            threading.Thread(
                target=answer_later, args=(connection,), daemon=True
            ).start()

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{server.getsockname()[1]:d}"
    server.close()
    for connection in held:
        connection.close()


def test_create_livekit_client_timeout(slow_livekit, settings):
    """A client given a timeout gives up after it, other clients keep the set one."""
    settings.LIVEKIT_CONFIGURATION = {
        **settings.LIVEKIT_CONFIGURATION,
        "url": slow_livekit,
    }
    settings.LIVEKIT_API_TIMEOUT_SECONDS = 5

    async def delete_room(client):
        try:
            return await client.room.delete_room(DeleteRoomRequest(room="room-abc"))
        finally:
            await client.aclose()

    @async_to_sync
    async def delete_rooms():
        patient = create_livekit_client()
        hasty = create_livekit_client(timeout=0.1)
        return await asyncio.gather(
            delete_room(patient), delete_room(hasty), return_exceptions=True
        )

    patient, hasty = delete_rooms()

    assert not isinstance(patient, BaseException)
    assert isinstance(hasty, TimeoutError)


class TimingOutClient:
    """A LiveKit client whose every call times out."""

    def __getattr__(self, name):
        return self

    async def __call__(self, *args, **kwargs):
        raise TimeoutError

    async def aclose(self):
        """Nothing to close."""


def delete_dispatch_rule():
    """Reach the delete call, past the listing that comes first."""
    with mock.patch.object(
        SIPManagement, "_list_dispatch_rules_ids", mock.AsyncMock(return_value=["r"])
    ):
        SIPManagement().delete_dispatch_rule("room")


LIVEKIT_SERVICE_CALLS = [
    pytest.param(
        lambda: ParticipantsManagement().mute("room", "id", "track"),
        ParticipantsManagementException,
        id="mute",
    ),
    pytest.param(
        lambda: ParticipantsManagement().remove("room", "id"),
        ParticipantsManagementException,
        id="remove",
    ),
    pytest.param(
        lambda: ParticipantsManagement().update("room", "id", name="n"),
        ParticipantsManagementException,
        id="update",
    ),
    pytest.param(
        lambda: ParticipantsManagement().check_if_in_meeting("room", "id"),
        ParticipantsManagementException,
        id="check_if_in_meeting",
    ),
    pytest.param(
        lambda: ParticipantsManagement().get_participant("room", "id"),
        ParticipantsManagementException,
        id="get_participant",
    ),
    pytest.param(
        lambda: RoomManagement.update_metadata("room", {}),
        RoomManagementException,
        id="update_metadata",
    ),
    pytest.param(
        lambda: RoomManagement.delete_room("room"),
        RoomManagementException,
        id="delete_room",
    ),
    pytest.param(
        lambda: SIPManagement().create_dispatch_rule(
            mock.Mock(pk="room", pin_code="1")
        ),
        SIPException,
        id="create_dispatch_rule",
    ),
    pytest.param(
        lambda: SIPManagement().has_dispatch_rule("room"),
        SIPException,
        id="has_dispatch_rule",
    ),
    pytest.param(delete_dispatch_rule, SIPException, id="delete_dispatch_rule"),
    pytest.param(
        lambda: notify_participants("room", {}),
        NotificationError,
        id="notify_participants",
    ),
]


@pytest.mark.parametrize(("call", "expected"), LIVEKIT_SERVICE_CALLS)
def test_a_livekit_timeout_raises_the_service_exception(call, expected):
    """A timed-out call fails the way a LiveKit error does, so callers handle it."""
    with (
        mock.patch("core.utils.create_livekit_client", return_value=TimingOutClient()),
        pytest.raises(expected) as error,
    ):
        call()

    assert error.type is expected
    assert isinstance(error.value.__cause__, TimeoutError)


@pytest.fixture
def unreachable_livekit(settings):
    """Make the default LiveKit cluster an address nothing listens on."""
    server = socket.create_server(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{server.getsockname()[1]:d}"
    server.close()
    settings.LIVEKIT_CONFIGURATION = {**settings.LIVEKIT_CONFIGURATION, "url": url}


@pytest.mark.usefixtures("unreachable_livekit")
@pytest.mark.parametrize(("call", "expected"), LIVEKIT_SERVICE_CALLS)
def test_an_unreachable_livekit_raises_the_service_exception(call, expected):
    """A LiveKit cluster that refuses connections fails a call the way a LiveKit
    error does, so callers handle it."""
    with pytest.raises(expected) as error:
        call()

    assert error.type is expected
    assert isinstance(error.value.__cause__, aiohttp.ClientConnectionError)


@pytest.mark.parametrize("verify_ssl", [True, False])
def test_create_livekit_client_closes_its_session(verify_ssl, settings):
    """Closing the client closes its session, whether SSL is verified or not."""
    settings.LIVEKIT_VERIFY_SSL = verify_ssl

    @async_to_sync
    async def open_and_close():
        client = create_livekit_client()
        await client.aclose()
        return client._session  # pylint: disable=protected-access

    session = open_and_close()

    assert session.closed
    assert session.connector is None


@pytest.mark.parametrize("verify_ssl", [True, False])
def test_create_livekit_client_ssl(verify_ssl, settings):
    """SSL is verified unless the setting turns it off."""
    settings.LIVEKIT_VERIFY_SSL = verify_ssl

    @async_to_sync
    async def ssl_of_new_client():
        client = create_livekit_client()
        ssl = client._session.connector._ssl  # pylint: disable=protected-access
        await client.aclose()
        return ssl

    assert (ssl_of_new_client() is not False) is verify_ssl


def test_create_livekit_client_custom_configuration():
    """A custom configuration picks the LiveKit the client talks to."""

    @async_to_sync
    async def url_of_new_client():
        client = create_livekit_client(
            {"api_key": "key", "api_secret": "secret", "url": "http://mock-url.com"}
        )
        url = client.room._client.host  # pylint: disable=protected-access
        await client.aclose()
        return url

    assert url_of_new_client().startswith("http://mock-url.com")


@pytest.mark.usefixtures("two_clusters")
@pytest.mark.parametrize(("name", "expected"), [(None, "paris"), ("lyon", "lyon")])
def test_create_livekit_client_cluster(name, expected):
    """A client calls its cluster on the API URL, with the cluster's key and secret.

    The default cluster is called when none is given.
    """
    cluster = get_livekit_cluster(name) if name else None
    expected_cluster = get_livekit_cluster(expected)

    @async_to_sync
    async def target_of_new_client():
        client = create_livekit_client(cluster=cluster)
        room_service = client.room
        await client.aclose()
        return (
            room_service._client.host,  # pylint: disable=protected-access
            room_service.api_key,
            room_service.api_secret,
        )

    assert target_of_new_client() == (
        expected_cluster.api_url,
        expected_cluster.api_key,
        expected_cluster.api_secret,
    )


@mock.patch("core.utils.create_livekit_client")
def test_notify_participants_error(mock_create_livekit_client):
    """Test participant notification with API error."""

    # Set up the mock LiveKitAPI and its behavior
    mock_api_instance = mock.Mock()
    mock_api_instance.room = mock.Mock()
    mock_api_instance.room.send_data = mock.AsyncMock(
        side_effect=TwirpError(msg="test error", code=123, status=123)
    )

    class MockResponse:
        """LiveKit API response mock with non-empty rooms list."""

        rooms = ["room-1"]

    mock_api_instance.room.list_rooms = mock.AsyncMock(return_value=MockResponse())

    mock_api_instance.aclose = mock.AsyncMock()
    mock_create_livekit_client.return_value = mock_api_instance

    # Call the function and expect an exception
    with pytest.raises(NotificationError, match="Failed to notify room participants"):
        notify_participants(room_name="room-number-1", notification_data={"foo": "foo"})

    # Verify that the service checked for existing rooms
    mock_api_instance.room.list_rooms.assert_called_once()

    # Verify send_data was called
    mock_api_instance.room.send_data.assert_called_once()

    # Verify aclose was still called after the exception
    mock_api_instance.aclose.assert_called_once()


@mock.patch("core.utils.create_livekit_client")
def test_notify_participants_success_no_room(mock_create_livekit_client):
    """Test the notify_participants function when the LiveKit room doesn't exist."""

    # Set up the mock LiveKitAPI and its behavior
    mock_api_instance = mock.Mock()
    mock_api_instance.room = mock.Mock()
    mock_api_instance.room.send_data = mock.AsyncMock()

    # Create a proper response object with an empty rooms list
    class MockResponse:
        """LiveKit API response mock with empty rooms list."""

        rooms = []

    mock_api_instance.room.list_rooms = mock.AsyncMock(return_value=MockResponse())
    mock_api_instance.aclose = mock.AsyncMock()
    mock_create_livekit_client.return_value = mock_api_instance

    notify_participants(room_name="room-number-1", notification_data={"foo": "foo"})

    # Verify that the service checked for existing rooms
    mock_api_instance.room.list_rooms.assert_called_once()

    # Verify the send_data method was not called since no room exists
    mock_api_instance.room.send_data.assert_not_called()

    # Verify the connection was properly closed
    mock_api_instance.aclose.assert_called_once()


@mock.patch("core.utils.create_livekit_client")
def test_notify_participants_success(mock_create_livekit_client):
    """Test successful participant notification."""

    # Set up the mock LiveKitAPI and its behavior
    mock_api_instance = mock.Mock()
    mock_api_instance.room = mock.Mock()
    mock_api_instance.room.send_data = mock.AsyncMock()

    class MockResponse:
        """LiveKit API response mock with non-empty rooms list."""

        rooms = ["room-1"]

    mock_api_instance.room.list_rooms = mock.AsyncMock(return_value=MockResponse())

    mock_api_instance.aclose = mock.AsyncMock()
    mock_create_livekit_client.return_value = mock_api_instance

    # Call the function
    notify_participants(room_name="room-number-1", notification_data={"foo": "foo"})

    # Verify that the service checked for existing rooms
    mock_api_instance.room.list_rooms.assert_called_once()

    # Verify the send_data method was called
    mock_api_instance.room.send_data.assert_called_once()
    send_data_request = mock_api_instance.room.send_data.call_args[0][0]
    assert send_data_request.room == "room-number-1"
    assert json.loads(send_data_request.data.decode("utf-8")) == {"foo": "foo"}
    assert send_data_request.kind == 0  # RELIABLE mode in Livekit protocol

    # Verify aclose was called
    mock_api_instance.aclose.assert_called_once()


def test_normalize_email():
    """The "normalize_email" function should strip and lowercase ASCII letters only."""
    assert normalize_email("  John.Doe@Example.COM ") == "john.doe@example.com"
    assert normalize_email("Dısk@Example.com") == "dısk@example.com"
    assert normalize_email("Diſk@Example.com") == "diſk@example.com"
    assert normalize_email("DisK@Example.com") == "disK@example.com"
    assert normalize_email("Élise@Example.com") == "Élise@example.com"
    assert normalize_email("") == ""
    assert normalize_email(None) == ""


@mock.patch("core.utils.create_livekit_client")
def test_notify_participants_on_the_placed_cluster(
    mock_create_livekit_client, two_livekit_clusters, django_assert_num_queries
):
    """Participants are notified on the LiveKit cluster their room is placed on."""
    _paris, lyon = two_livekit_clusters
    Placement.objects.create(room_name="room-number-1", cluster="lyon")
    mock_create_livekit_client.return_value = mock.AsyncMock()

    with django_assert_num_queries(1):
        notify_participants(room_name="room-number-1", notification_data={"foo": "foo"})

    mock_create_livekit_client.assert_called_once_with(cluster=lyon)


@mock.patch("core.utils.create_livekit_client")
def test_notify_participants_on_the_given_cluster(
    mock_create_livekit_client, two_livekit_clusters, django_assert_num_queries
):
    """Participants are notified on the cluster given, whatever the placement."""
    paris, _lyon = two_livekit_clusters
    Placement.objects.create(room_name="room-number-1", cluster="lyon")
    mock_create_livekit_client.return_value = mock.AsyncMock()

    with django_assert_num_queries(0):
        notify_participants(
            room_name="room-number-1",
            notification_data={"foo": "foo"},
            cluster=paris,
        )

    mock_create_livekit_client.assert_called_once_with(cluster=paris)
