"""
Test rooms API endpoints in the Meet core app: start recording.
"""

# pylint: disable=redefined-outer-name,unused-argument,no-member,too-many-lines

from unittest import mock

import pytest
from livekit import api as livekit_api
from rest_framework.test import APIClient

from ...api.viewsets import RoomViewSet
from ...audit.testing import capture_audit, find_events
from ...factories import RoomFactory, UserFactory
from ...models import Recording, Room, RoomAccessLevel
from ...recording.worker.exceptions import RecordingStartError

pytestmark = pytest.mark.django_db


@pytest.fixture
def mock_worker_service():
    """Mock worker service."""
    return mock.Mock()


@pytest.fixture
def mock_worker_service_factory(mock_worker_service):
    """Mock worker service factory."""
    with mock.patch(
        "core.api.viewsets.get_worker_service",
        return_value=mock_worker_service,
    ) as mock_worker_service_factory:
        yield mock_worker_service_factory


@pytest.fixture
def mock_worker_manager(mock_worker_service):
    """Mock worker service mediator."""
    with mock.patch("core.api.viewsets.WorkerServiceMediator") as mock_mediator_class:
        mock_mediator = mock.Mock()
        mock_mediator_class.return_value = mock_mediator
        yield mock_mediator


@pytest.mark.parametrize(
    "recording_enabled, expected_status",
    [(True, 401), (False, 404)],
)
def test_start_recording_anonymous(settings, recording_enabled, expected_status):
    """Anonymous users should not be allowed to start room recordings."""
    settings.RECORDING_ENABLE = recording_enabled
    room = RoomFactory()
    client = APIClient()

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )

    assert response.status_code == expected_status
    assert Recording.objects.count() == 0


@pytest.mark.parametrize("authenticated_participants_enabled", [True, False])
def test_start_recording_restricted_room_non_owner_and_non_administrator(
    settings, authenticated_participants_enabled
):
    """
    On restricted rooms, non-owner and non-administrator users should not be
    allowed to start recordings, whether or not authenticated participants
    are allowed to record.
    """
    settings.RECORDING_ENABLE = True
    settings.RECORDING_AUTHENTICATED_PARTICIPANTS_ENABLED = (
        authenticated_participants_enabled
    )
    room = RoomFactory(access_level=RoomAccessLevel.RESTRICTED)
    user = UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )

    assert response.status_code == 403
    assert Recording.objects.count() == 0


def test_start_recording_recording_disabled(settings):
    """Should fail if recording is disabled for the room."""
    settings.RECORDING_ENABLE = False

    room = RoomFactory()
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found."}
    assert Recording.objects.count() == 0


def test_start_recording_missing_mode(settings):
    """Should fail if recording mode is not provided."""
    settings.RECORDING_ENABLE = True

    room = RoomFactory()
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/rooms/{room.id}/start-recording/", {})

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid request."}
    assert Recording.objects.count() == 0


def test_start_recording_worker_error(
    mock_worker_service_factory, mock_worker_manager, settings
):
    """Should handle worker service errors appropriately."""
    settings.RECORDING_ENABLE = True

    room = RoomFactory()
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    # Configure mock mediator to raise error
    mock_start = mock.Mock()
    mock_start.side_effect = RecordingStartError("Failed to connect to worker")

    mock_worker_manager.start = mock_start

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )

    mock_worker_service_factory.assert_called_once_with(mode="screen_recording")

    assert response.status_code == 502
    assert response.json() == {
        "error": f"Recording failed to start for room {room.slug}"
    }

    # Recording object should be created even if worker fails, and moved out
    # of the unique-constraint window so the room is not locked.
    assert Recording.objects.count() == 1
    recording = Recording.objects.first()
    assert recording.room == room
    assert recording.mode == "screen_recording"
    assert recording.status == "failed_to_start"

    # Verify recording access details
    assert recording.accesses.count() == 1
    access = recording.accesses.first()
    assert access.user == user
    assert access.role == "owner"


@pytest.mark.parametrize(
    "status",
    ["active", "initiated"],
)
def test_start_recording_conflict_when_already_in_progress(
    status, mock_worker_service_factory, mock_worker_manager, settings
):
    """Should return 409 when a second start is attempted while a recording is already active."""
    settings.RECORDING_ENABLE = True

    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")

    # Pre-existing active recording for the same room.
    Recording.objects.create(room=room, mode="screen_recording", status="active")

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )

    assert response.status_code == 409
    assert response.json() == {
        "error": f"A recording is already in progress for room {room.slug}"
    }
    # No new recording row, no access row leaked from the rolled-back transaction.
    assert Recording.objects.count() == 1
    assert Recording.objects.first().accesses.count() == 0
    mock_worker_manager.start.assert_not_called()


def test_start_recording_after_worker_failure_unblocks_room(
    mock_worker_service_factory, mock_worker_manager, settings
):
    """Should allow a new recording when the previous recording failed."""
    settings.RECORDING_ENABLE = True

    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")

    mock_worker_manager.start = mock.Mock(
        side_effect=[RecordingStartError("boom"), None]
    )

    client = APIClient()
    client.force_login(user)

    first = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )
    assert first.status_code == 502

    second = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )
    assert second.status_code == 201
    assert Recording.objects.count() == 2


def test_start_recording_success(
    mock_worker_service_factory, mock_worker_manager, settings
):
    """Should successfully start recording when everything is configured correctly."""
    settings.RECORDING_ENABLE = True

    room = RoomFactory()
    user = UserFactory()
    # Make user the room owner
    room.accesses.create(user=user, role="owner")

    mock_start = mock.Mock()
    mock_worker_manager.start = mock_start

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )

    mock_worker_service_factory.assert_called_once_with(mode="screen_recording")

    assert response.status_code == 201
    assert response.json() == {
        "message": f"Recording successfully started for room {room.slug}"
    }

    # Verify the mediator was called with the recording
    recording = Recording.objects.first()
    mock_start.assert_called_once_with(recording)

    assert recording.room == room
    assert recording.mode == "screen_recording"

    # Verify recording access details
    assert recording.accesses.count() == 1
    access = recording.accesses.first()
    assert access.user == user
    assert access.role == "owner"


@pytest.mark.parametrize("value", ["fr", "en", "nl", "de"])
def test_start_recording_options_language_valid(
    settings, mock_worker_service_factory, mock_worker_manager, value
):
    """Should accept a valid ISO 639-1 language code."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": value}},
        format="json",
    )

    assert response.status_code == 201

    recording = Recording.objects.get(room=room)
    assert recording.options == {"language": value}


@pytest.mark.parametrize("value", ["invalid-value", "francais", "123", "en-us", ""])
def test_start_recording_options_language_invalid(
    settings, mock_worker_service_factory, mock_worker_manager, value
):
    """Invalid language codes must be rejected."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": value}},
        format="json",
    )

    assert response.status_code == 400
    assert "detail" in response.json()
    # Verify no recording was created
    assert not Recording.objects.filter(room=room).exists()


def test_start_recording_options_language_null(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Should accept null language (triggers auto-detection)."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": None}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {}


@pytest.mark.parametrize("value", [True, 1, "y", "on", "true", "yes", "t"])
def test_start_recording_options_transcribe_valid_true(
    settings, mock_worker_service_factory, mock_worker_manager, value
):
    """Should accept transcribe with any valid pydantic true values."""
    settings.RECORDING_ENABLE = True
    settings.METADATA_COLLECTOR_ENABLED = False
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"transcribe": value}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {"transcribe": True}


@pytest.mark.parametrize("value", [False, 0, "n", "off", "false", "no", "f"])
def test_start_recording_options_transcribe_valid_false(
    settings, mock_worker_service_factory, mock_worker_manager, value
):
    """Should accept transcribe with any valid pydantic false values."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"transcribe": value}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {"transcribe": False}


def test_start_recording_options_transcribe_null(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Should accept transcribe=null (falls back to application default)."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"transcribe": None}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {}


def test_start_recording_options_null(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Should accept options=null."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": None},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {}


def test_start_recording_options_omitted(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Should accept a request with no options field at all."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {}


def test_start_recording_options_unknown_field_rejected(settings):
    """Should reject unknown fields in options (extra='forbid')."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"unknown_field": "value"}},
        format="json",
    )

    assert response.status_code == 400


def test_start_recording_options_encoding_valid(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Should accept a valid encoding configuration."""
    settings.RECORDING_ENABLE = True
    settings.RECORDING_CUSTOM_ENCODING_ENABLED = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {
            "mode": "screen_recording",
            "options": {"encoding": {"resolution": "720p", "profile": "talking_heads"}},
        },
        format="json",
    )

    assert response.status_code == 201


def test_start_recording_options_encoding_rejected_when_custom_encoding_disabled(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Per-recording encoding is rejected when RECORDING_CUSTOM_ENCODING_ENABLED is off."""
    settings.RECORDING_ENABLE = True
    settings.RECORDING_CUSTOM_ENCODING_ENABLED = False
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {
            "mode": "screen_recording",
            "options": {"encoding": {"resolution": "720p", "profile": "talking_heads"}},
        },
        format="json",
    )

    assert response.status_code == 400
    assert not Recording.objects.filter(room=room).exists()


def test_start_recording_persists_resolved_encoding(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """The resolved encoding should be persisted in recording.options alongside
    the requested resolution/profile for traceability."""
    settings.RECORDING_ENABLE = True
    settings.RECORDING_CUSTOM_ENCODING_ENABLED = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {
            "mode": "screen_recording",
            "options": {"encoding": {"resolution": "720p", "profile": "talking_heads"}},
        },
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options["encoding"] == {
        "resolution": "720p",
        "profile": "talking_heads",
        "resolved": {
            "audio_bitrate": settings.RECORDING_ENCODING_AUDIO_BITRATE_KBPS,
            "key_frame_interval": settings.RECORDING_ENCODING_KEY_FRAME_INTERVAL_S,
            "video_codec": livekit_api.VideoCodec.H264_MAIN,
            "audio_codec": livekit_api.AudioCodec.AAC,
            "audio_frequency": 48000,
            "width": 1280,
            "height": 720,
            "framerate": 15,
            "video_bitrate": 700,
        },
    }


def test_start_recording_resolution_only_uses_default_profile(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """An encoding without a profile should resolve the default profile."""
    settings.RECORDING_ENABLE = True
    settings.RECORDING_CUSTOM_ENCODING_ENABLED = True
    settings.RECORDING_ENCODING_DEFAULT_PROFILE = "talking_heads"
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"encoding": {"resolution": "540p"}}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    resolved = recording.options["encoding"]["resolved"]
    assert resolved["width"] == 960
    assert resolved["height"] == 540
    assert resolved["framerate"] == 15
    assert resolved["video_bitrate"] == 400
    # The requested payload is persisted as sent: no profile was asked for.
    assert "profile" not in recording.options["encoding"]


def test_start_recording_forwards_resolved_encoding_to_worker(
    settings, mock_worker_service, mock_worker_service_factory
):
    """The resolved encoding should passed on to the worker."""
    settings.RECORDING_ENABLE = True
    settings.RECORDING_CUSTOM_ENCODING_ENABLED = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    mock_worker_service.start.return_value = "egress-123"

    with mock.patch("core.services.room_management.RoomManagement.update_metadata"):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/start-recording/",
            {
                "mode": "screen_recording",
                "options": {
                    "encoding": {"resolution": "720p", "profile": "talking_heads"}
                },
            },
            format="json",
        )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    mock_worker_service.start.assert_called_once_with(
        str(room.id),
        recording.id,
        encoding_options=recording.options["encoding"]["resolved"],
    )


def test_start_recording_options_encoding_invalid_resolution(settings):
    """Should reject invalid encoding resolution values."""
    settings.RECORDING_ENABLE = True
    settings.RECORDING_CUSTOM_ENCODING_ENABLED = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"encoding": {"resolution": "4K"}}},
        format="json",
    )

    assert response.status_code == 400


def test_start_recording_options_encoding_unknown_key_rejected(settings):
    """Should reject unknown keys in encoding configuration."""
    settings.RECORDING_ENABLE = True
    settings.RECORDING_CUSTOM_ENCODING_ENABLED = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {
            "mode": "screen_recording",
            "options": {"encoding": {"bitrate": 9000}},
        },
        format="json",
    )

    assert response.status_code == 400


def test_start_recording_options_without_encoding_unchanged(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Requests without encoding should keep existing options behavior."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": "fr"}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {"language": "fr"}


@pytest.mark.parametrize("value", ["foo", 12])
def test_start_recording_options_invalid_transcribe_type(settings, value):
    """Should reject non-boolean transcribe values."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"transcribe": value}},
        format="json",
    )

    assert response.status_code == 400


@pytest.mark.parametrize("value", ["screen_recording", "transcript"])
def test_start_recording_options_original_mode_valid(
    settings, mock_worker_service_factory, mock_worker_manager, value
):
    """Should accept valid recording mode choices for original_mode."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"original_mode": value}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {"original_mode": value}


def test_start_recording_options_original_mode_null(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Should accept original_mode=null."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"original_mode": None}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {}


def test_start_recording_options_original_mode_omitted(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Should accept a request with original_mode omitted."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {}


def test_start_recording_calls_metadata_collector_start(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Should call MetadataCollectorService.start when conditions are met."""
    settings.RECORDING_ENABLE = True
    settings.METADATA_COLLECTOR_ENABLED = True

    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    with mock.patch(
        "core.api.viewsets.MetadataCollectorService"
    ) as mock_collector_class:
        mock_collector = mock.Mock()
        mock_collector_class.return_value = mock_collector

        response = client.post(
            f"/api/v1.0/rooms/{room.id}/start-recording/",
            {
                "mode": "screen_recording",
                "options": {"transcribe": True, "collect_metadata": True},
            },
            format="json",
        )

    assert response.status_code == 201

    recording = Recording.objects.get(room=room)
    mock_collector.start.assert_called_once_with(recording)


@pytest.mark.parametrize(
    "metadata_enabled,options",
    [
        # Metadata collector disabled, regardless of transcribe option
        (False, {"transcribe": True}),
        (False, {"transcribe": False}),
        (False, None),
        # Metadata collector enabled, but transcribe is False or missing
        (True, {"transcribe": False}),
        (True, None),
        # Metadata collector enabled, transcribe True, but collect_metadata explicitly False
        (True, {"transcribe": True, "collect_metadata": False}),
    ],
)
def test_start_recording_does_not_call_metadata_collector_start_when_conditions_not_met(
    settings,
    mock_worker_service_factory,
    mock_worker_manager,
    metadata_enabled,
    options,
):
    """Should not call MetadataCollectorService.start when conditions are not met."""
    settings.RECORDING_ENABLE = True
    settings.METADATA_COLLECTOR_ENABLED = metadata_enabled

    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    payload = {"mode": "screen_recording"}
    if options is not None:
        payload["options"] = options

    with mock.patch(
        "core.api.viewsets.MetadataCollectorService"
    ) as mock_collector_class:
        mock_collector = mock.Mock()
        mock_collector_class.return_value = mock_collector

        response = client.post(
            f"/api/v1.0/rooms/{room.id}/start-recording/",
            payload,
            format="json",
        )

    assert response.status_code == 201
    mock_collector.start.assert_not_called()


@pytest.mark.parametrize("value", ["invalid_mode", "foo", 123, "SCREEN_RECORDING"])
def test_start_recording_options_original_mode_invalid(settings, value):
    """Should reject invalid recording mode values for original_mode."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"original_mode": value}},
        format="json",
    )

    assert response.status_code == 400


def test_start_recording_is_audited(
    settings, mock_worker_service_factory, mock_worker_manager, audit_events
):
    """A started screen recording names the recording and its mode."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording"},
    )

    assert response.status_code == 201

    recording = Recording.objects.get(room=room)
    [event] = find_events(audit_events, "recording.start")

    assert event["event"]["type"] == ["start"]
    assert event["lasuite"]["outcome"] == "success"
    assert event["user"]["id"] == str(user.pk)
    assert event["entity"]["target"] == {
        "id": str(recording.pk),
        "sub_type": "recording",
        "raw": {
            "room_id": str(room.pk),
            "room_slug": room.slug,
            "status": "initiated",
            "mode": "screen_recording",
            "requested_mode": "screen_recording",
            "is_transcribed": False,
        },
    }
    assert event["lasuite"]["details"] == {"collect_metadata": False}


def test_start_recording_transcript_with_screen_capture_is_audited(
    settings, mock_worker_service_factory, mock_worker_manager, audit_events
):
    """A transcript recorded with the screen is told apart from a screen recording."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {
            "mode": "screen_recording",
            "options": {"transcribe": True, "original_mode": "transcript"},
        },
        format="json",
    )

    assert response.status_code == 201

    [event] = find_events(audit_events, "recording.start")
    target = event["entity"]["target"]["raw"]

    assert target["mode"] == "screen_recording"
    assert target["requested_mode"] == "transcript"
    assert target["is_transcribed"] is True


def test_start_recording_conflict_is_audited_on_the_room(
    settings, mock_worker_service_factory, mock_worker_manager, audit_events
):
    """A conflicting start is a failure aimed at the room, no recording existing."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    Recording.objects.create(room=room, mode="screen_recording", status="active")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "transcript"},
    )

    assert response.status_code == 409

    [event] = find_events(audit_events, "recording.start")

    assert event["lasuite"]["outcome"] == "failure"
    assert event["event"]["reason"] == "conflict"
    assert event["entity"]["target"]["sub_type"] == "room"
    assert event["entity"]["target"]["id"] == str(room.pk)


def test_start_recording_worker_error_is_audited(
    settings, mock_worker_service_factory, mock_worker_manager, audit_events
):
    """A recording the worker could not start is a failure on that recording."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    mock_worker_manager.start = mock.Mock(side_effect=RecordingStartError("boom"))
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "transcript"},
    )

    assert response.status_code == 502

    [event] = find_events(audit_events, "recording.start")

    assert event["lasuite"]["outcome"] == "failure"
    assert event["http"]["response"]["status_code"] == 502
    assert event["entity"]["target"]["id"] == str(Recording.objects.get().pk)
    assert event["entity"]["target"]["raw"]["mode"] == "transcript"
    assert event["entity"]["target"]["raw"]["is_transcribed"] is True


def test_start_recording_anonymous_is_audited(settings):
    """An anonymous attempt is denied."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()

    with capture_audit() as events:
        response = APIClient().post(
            f"/api/v1.0/rooms/{room.id}/start-recording/",
            {"mode": "screen_recording"},
        )

    assert response.status_code == 401

    [event] = find_events(events, "recording.start")

    assert event["lasuite"]["outcome"] == "denied"
    assert event["lasuite"]["actor"]["type"] == "anonymous"


@pytest.mark.parametrize("mode", ["screen_recording", "transcript"])
def test_start_recording_encrypted_room(
    mode, settings, mock_worker_service_factory, mock_worker_manager
):
    """
    An encrypted room cannot be recorded, as the media the server would
    capture is unreadable.
    """
    settings.RECORDING_ENABLE = True
    room = RoomFactory(encryption_mode="basic")
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/", {"mode": mode}
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Recording is not available for this room."}
    assert Recording.objects.count() == 0
    mock_worker_service_factory.assert_not_called()
    mock_worker_manager.start.assert_not_called()


def test_start_recording_room_encrypted_after_load(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """A room encrypted while a start is in flight should not be recorded."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    original_get_object = RoomViewSet.get_object

    def encrypt_after_load(self):
        loaded_room = original_get_object(self)
        Room.objects.filter(pk=loaded_room.pk).update(encryption_mode="basic")
        return loaded_room

    with mock.patch.object(RoomViewSet, "get_object", encrypt_after_load):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/start-recording/",
            {"mode": "screen_recording"},
        )

    assert response.status_code == 400
    assert response.json() == {"detail": "Recording is not available for this room."}
    assert Recording.objects.count() == 0
    mock_worker_service_factory.assert_not_called()
    mock_worker_manager.start.assert_not_called()


@pytest.mark.parametrize(
    "value",
    [
        "zh",  # Chinese
        "ar",  # Arabic
        "ko",  # Korean
        "ja",  # Japanese
        "pt",  # Portuguese
        "hi",  # Hindi
        "yue",  # Cantonese
    ],
)
def test_start_recording_options_language_valid_extended(
    settings, mock_worker_service_factory, mock_worker_manager, value
):
    """Should accept all valid Whisper-supported ISO 639-1 language codes."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": value}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {"language": value}


def test_start_recording_options_language_empty_string_rejected(settings):
    """Empty string language should be rejected."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": ""}},
        format="json",
    )

    assert response.status_code == 400
    assert not Recording.objects.filter(room=room).exists()


def test_start_recording_options_language_non_string_rejected(settings):
    """Non-string language values should be rejected."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": 123}},
        format="json",
    )

    assert response.status_code == 400
    assert not Recording.objects.filter(room=room).exists()


def test_start_recording_options_language_unsupported_iso_code(settings):
    """Should reject valid ISO 639-1 codes not supported by Whisper."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    # "na" is a valid ISO 639-1 code (Nauru) but not supported by Whisper
    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": "na"}},
        format="json",
    )

    assert response.status_code == 400
    assert not Recording.objects.filter(room=room).exists()


def test_start_recording_options_language_validation_preserves_existing_behavior(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Ensure valid language requests continue to work as before."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {
            "mode": "screen_recording",
            "options": {"language": "en", "transcribe": True},
        },
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options["language"] == "en"
    assert recording.options["transcribe"] is True
    assert recording.status == "initiated"


def test_start_recording_options_language_does_not_affect_null_behavior(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Null language (auto-detection) should still work."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {"language": None}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {}


def test_start_recording_options_language_does_not_affect_omitted_behavior(
    settings, mock_worker_service_factory, mock_worker_manager
):
    """Omitted language should still work."""
    settings.RECORDING_ENABLE = True
    room = RoomFactory()
    user = UserFactory()
    room.accesses.create(user=user, role="owner")
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/rooms/{room.id}/start-recording/",
        {"mode": "screen_recording", "options": {}},
        format="json",
    )

    assert response.status_code == 201
    recording = Recording.objects.get(room=room)
    assert recording.options == {}

