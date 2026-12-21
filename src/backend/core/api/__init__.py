"""Meet core API endpoints"""

from django.conf import settings
from django.core.exceptions import ValidationError

from rest_framework import exceptions as drf_exceptions
from rest_framework import views as drf_views
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.livekit.clusters import get_default_livekit_cluster
from core.livekit.exceptions import LiveKitRoomEndedError, LiveKitRoomUnavailableError
from core.utils import build_telephony_config

from .exceptions import LiveKitRoomUnavailable, MeetingEnded


def exception_handler(exc, context):
    """Handle Django ValidationError as an accepted exception, answer a
    LiveKit room that cannot be joined for now with a 503, and one whose
    meeting ended with a 409.

    For the parameters, see ``exception_handler``
    This code comes from twidi's gist:
    https://gist.github.com/twidi/9d55486c36b6a51bdcb05ce3a763e79f
    """
    if isinstance(exc, ValidationError):
        if hasattr(exc, "message_dict"):
            detail = exc.message_dict
        elif hasattr(exc, "message"):
            detail = exc.message
        elif hasattr(exc, "messages"):
            detail = exc.messages
        else:
            detail = ""

        exc = drf_exceptions.ValidationError(detail=detail)

    elif isinstance(exc, LiveKitRoomUnavailableError):
        exc = LiveKitRoomUnavailable()

    elif isinstance(exc, LiveKitRoomEndedError):
        exc = MeetingEnded()

    return drf_views.exception_handler(exc, context)


# pylint: disable=unused-argument
@api_view(["GET"])
def get_frontend_configuration(request):
    """Returns the frontend configuration dict as configured in settings."""
    frontend_configuration = {
        "LANGUAGE_CODE": settings.LANGUAGE_CODE,
        "recording": {
            "is_enabled": settings.RECORDING_ENABLE,
            "available_modes": settings.RECORDING_WORKER_CLASSES.keys(),
            "expiration_days": settings.RECORDING_EXPIRATION_DAYS,
            "max_duration": settings.RECORDING_MAX_DURATION,
            "encoding": {
                "is_custom_enabled": settings.RECORDING_CUSTOM_ENCODING_ENABLED,
                "available_resolutions": list(
                    settings.RECORDING_ENCODING_AVAILABLE_RESOLUTIONS.keys()
                ),
                "available_profiles": list(
                    settings.RECORDING_ENCODING_AVAILABLE_PROFILES.keys()
                ),
                "default_resolution": settings.RECORDING_ENCODING_DEFAULT_RESOLUTION,
                "default_profile": settings.RECORDING_ENCODING_DEFAULT_PROFILE,
            },
            "authenticated_participants_enabled": (
                settings.RECORDING_AUTHENTICATED_PARTICIPANTS_ENABLED
            ),
        },
        "background_image": {
            "upload_is_enabled": settings.FILE_UPLOAD_ENABLED,
            "max_count_by_user": settings.FILE_UPLOAD_RESTRICTIONS["background_image"][
                "max_count_by_user"
            ],
            "max_size": settings.FILE_UPLOAD_RESTRICTIONS["background_image"][
                "max_size"
            ],
            "allowed_extensions": settings.FILE_UPLOAD_RESTRICTIONS["background_image"][
                "allowed_extensions"
            ],
            "allowed_mimetypes": settings.FILE_UPLOAD_RESTRICTIONS["background_image"][
                "allowed_mimetypes"
            ],
        },
        "telephony": build_telephony_config(),
        "resource": {
            "default_access_level": settings.RESOURCE_DEFAULT_ACCESS_LEVEL,
        },
        "subtitle": {"enabled": settings.ROOM_SUBTITLE_ENABLED},
        "diagnostics": {"connection_test_enabled": settings.CONNECTION_TEST_ENABLED},
        "livekit": {
            "url": get_default_livekit_cluster().url,
            "force_wss_protocol": settings.LIVEKIT_FORCE_WSS_PROTOCOL,
            "enable_firefox_proxy_workaround": settings.LIVEKIT_ENABLE_FIREFOX_PROXY_WORKAROUND,
            "default_sources": settings.LIVEKIT_DEFAULT_SOURCES,
            "default_video_codec": settings.LIVEKIT_DEFAULT_VIDEO_CODEC,
            "connection_recovery": settings.LIVEKIT_CONNECTION_RECOVERY_ENABLED,
            "reconnect": {
                "backoff_enabled": settings.LIVEKIT_RECONNECT_BACKOFF_ENABLED,
                "base_delay_ms": settings.LIVEKIT_RECONNECT_BASE_DELAY_MS,
                "max_delay_ms": settings.LIVEKIT_RECONNECT_MAX_DELAY_MS,
                "give_up_after_ms": settings.LIVEKIT_RECONNECT_GIVE_UP_AFTER_MS,
                "backoff_reset_ms": settings.LIVEKIT_RECONNECT_BACKOFF_RESET_MS,
            },
        },
        "allow_unregistered_rooms": settings.ALLOW_UNREGISTERED_ROOMS,
        "authenticated_users_can_edit_display_name": (
            settings.AUTHENTICATED_PARTICIPANTS_CAN_EDIT_DISPLAY_NAME
        ),
        "encryption": {"is_enabled": settings.ENCRYPTION_ENABLED},
    }
    frontend_configuration.update(settings.FRONTEND_CONFIGURATION)
    return Response(frontend_configuration)
