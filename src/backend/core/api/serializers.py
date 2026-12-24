"""Client serializers for the Meet core app."""

# pylint: disable=abstract-method,no-name-in-module
import logging
from os.path import splitext
from typing import Literal
from urllib.parse import quote

from django.conf import settings
from django.core import signing
from django.core.exceptions import SuspiciousOperation

# pylint: disable=abstract-method,no-name-in-module
from django.utils.translation import gettext_lazy as _

from django_pydantic_field.rest_framework import SchemaField
from pydantic import (
    BaseModel,
    Field,
    field_serializer,
    field_validator,
)
from pydantic import ValidationError as PydanticValidationError
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from timezone_field.rest_framework import TimeZoneSerializerField

from core import models, utils
from core.api.exceptions import ensure_room_not_deleted
from core.services.lobby import LobbyService

logger = logging.getLogger(__name__)

DISPLAY_NAME_MAX_LENGTH = 255


def validate_display_name_byte_length(value):
    """Reject display names LiveKit would refuse.

    LiveKit limits the participant name by its UTF-8 encoded size, not by its
    number of characters, so a name made of multi-byte characters can pass the
    `max_length` check while still being rejected by the LiveKit server.
    """

    if not value or len(value) > DISPLAY_NAME_MAX_LENGTH:
        return

    if len(value.encode("utf-8", errors="surrogatepass")) > DISPLAY_NAME_MAX_LENGTH:
        raise serializers.ValidationError(
            _("Ensure this field has no more than %(max_bytes)d bytes.")
            % {"max_bytes": DISPLAY_NAME_MAX_LENGTH},
            code="max_bytes",
        )


def ensure_encryption_is_enabled(encryption_mode):
    """Reject an encryption mode when encryption is disabled on the server."""
    if (
        encryption_mode != models.EncryptionMode.NONE
        and not settings.ENCRYPTION_ENABLED
    ):
        raise serializers.ValidationError(
            _("Encryption is not enabled on this server.")
        )


def validate_room_encryption_mode(room, encryption_mode):
    """Check that a room can take an encryption mode, unless it already has it.

    The room is None when it is being created.
    """
    if room is not None and room.encryption_mode == encryption_mode:
        return encryption_mode

    ensure_encryption_is_enabled(encryption_mode)

    if (
        room is not None
        and encryption_mode != models.EncryptionMode.NONE
        and room.recordings.filter(
            status__in=[
                models.RecordingStatusChoices.INITIATED,
                models.RecordingStatusChoices.ACTIVE,
            ]
        ).exists()
    ):
        raise serializers.ValidationError(
            _("A room cannot be encrypted while it is being recorded.")
        )

    return encryption_mode


class AccessLevelField(serializers.ChoiceField):
    """A room's access level, under the one key every reader already reads."""

    def __init__(self, **kwargs):
        """Take the model's choices and the attribute that answers in force."""
        self.attribute = kwargs.pop("attribute", "effective_access_level")
        super().__init__(choices=models.RoomAccessLevel.choices, **kwargs)

    def get_attribute(self, instance):
        """Answer the level in force, not the one stored for it."""
        return getattr(instance, self.attribute)

    def to_internal_value(self, data):
        """Refuse a level this instance forbids."""
        access_level = super().to_internal_value(data)
        if models.is_public_level_forbidden(access_level):
            raise serializers.ValidationError(
                _("Public rooms are not allowed on this instance.")
            )
        return access_level


class UserSerializer(serializers.ModelSerializer):
    """Serialize users."""

    timezone = TimeZoneSerializerField()
    default_room_access_level = AccessLevelField(
        required=False,
        allow_null=True,
        allow_blank=True,
        attribute="effective_default_room_access_level",
    )

    class Meta:
        model = models.User
        fields = [
            "id",
            "email",
            "full_name",
            "short_name",
            "timezone",
            "language",
            "default_room_access_level",
            "default_room_configuration",
            "default_room_encryption_mode",
        ]
        read_only_fields = ["id", "email", "full_name", "short_name"]

    def validate_default_room_configuration(self, value):
        """Validate the default room configuration against the RoomConfiguration schema."""
        if value is None or value == {}:
            return value
        try:
            RoomConfiguration.model_validate(value)
        except PydanticValidationError as e:
            raise serializers.ValidationError(e.errors()) from e
        return value

    def validate_default_room_encryption_mode(self, value):
        """Check that encryption is enabled, unless the user keeps their mode."""
        if self.instance is None or self.instance.default_room_encryption_mode != value:
            ensure_encryption_is_enabled(value)
        return value


class UserLightSerializer(serializers.ModelSerializer):
    """Serialize users with limited fields."""

    class Meta:
        model = models.User
        fields = ["id", "full_name", "short_name"]
        read_only_fields = ["id", "full_name", "short_name"]


class ResourceAccessSerializerMixin:
    """
    A serializer mixin to share controlling that the logged-in user submitting a room access object
    is administrator on the targeted room.
    """

    # pylint: disable=too-many-boolean-expressions
    def validate(self, data):
        """
        Check access rights specific to writing (create/update)
        """
        request = self.context.get("request", None)
        user = getattr(request, "user", None)
        if (
            # Update
            self.instance
            and (
                data.get("role") == models.RoleChoices.OWNER
                and not self.instance.resource.is_owner(user)
                or self.instance.role == models.RoleChoices.OWNER
                and self.instance.user != user
            )
        ) or (
            # Create
            not self.instance
            and data.get("role") == models.RoleChoices.OWNER
            and not data["resource"].is_owner(user)
        ):
            raise PermissionDenied(
                "Only owners of a room can assign other users as owners."
            )
        return data

    def validate_resource(self, resource):
        """The logged-in user must be administrator of the resource."""
        request = self.context.get("request", None)
        user = getattr(request, "user", None)

        if not (
            user and user.is_authenticated and resource.is_administrator_or_owner(user)
        ):
            raise PermissionDenied(
                _("You must be administrator or owner of a room to add accesses to it.")
            )

        ensure_room_not_deleted(resource)
        return resource


class ResourceAccessSerializer(
    ResourceAccessSerializerMixin, serializers.ModelSerializer
):
    """Serialize Room to User accesses for the API."""

    class Meta:
        model = models.ResourceAccess
        fields = ["id", "user", "resource", "role"]
        read_only_fields = ["id"]

    def update(self, instance, validated_data):
        """Make "user" and "resource" fields readonly but only on update."""
        validated_data.pop("resource", None)
        validated_data.pop("user", None)
        return super().update(instance, validated_data)


class NestedResourceAccessSerializer(ResourceAccessSerializer):
    """Serialize Room accesses for the API with full nested user."""

    user = UserSerializer(read_only=True)


class ListRoomSerializer(serializers.ModelSerializer):
    """Serialize Room model for a list API endpoint."""

    access_level = serializers.ReadOnlyField(source="effective_access_level")

    class Meta:
        model = models.Room
        fields = ["id", "name", "slug", "access_level"]
        read_only_fields = ["id", "slug"]


class RoomSerializer(serializers.ModelSerializer):
    """Serialize Room model for the API."""

    access_level = AccessLevelField(required=False)

    class Meta:
        model = models.Room
        fields = [
            "id",
            "name",
            "slug",
            "configuration",
            "access_level",
            "pin_code",
            "encryption_mode",
        ]
        read_only_fields = ["id", "slug", "pin_code"]

    def validate_configuration(self, value):
        """Validate room configuration against the RoomConfiguration schema."""
        if value is None or value == {}:
            return value
        try:
            RoomConfiguration.model_validate(value)
        except PydanticValidationError as e:
            raise serializers.ValidationError(e.errors()) from e
        return value

    def validate_encryption_mode(self, value):
        """Check that the room can take this encryption mode."""
        return validate_room_encryption_mode(self.instance, value)

    def to_representation(self, instance):
        """Add accesses only for administrator and owner users."""
        output = super().to_representation(instance)
        request = self.context.get("request")

        if not request:
            return output

        if "role" in self.context:
            role = self.context["role"]
        else:
            role = instance.get_role(request.user)

        is_admin_or_owner = models.RoleChoices.check_administrator_role(
            role
        ) or models.RoleChoices.check_owner_role(role)

        if is_admin_or_owner:
            access_serializer = NestedResourceAccessSerializer(
                instance.accesses.select_related("resource", "user").all(),
                context=self.context,
                many=True,
            )
            output["accesses"] = access_serializer.data

            # Only the host is shown the picker, so only the host is told the
            # level their room is stored at when it is not the one in force.
            if instance.access_level != instance.effective_access_level:
                output["stored_access_level"] = instance.access_level

        if not instance.is_sip_available:
            output["pin_code"] = None

        if not LobbyService.can_bypass_lobby(
            room=instance, user=request.user, role=role
        ):
            del output["pin_code"]

        return output


class RecordingSerializer(serializers.ModelSerializer):
    """Serialize Recording for the API."""

    room = ListRoomSerializer(read_only=True)

    class Meta:
        model = models.Recording
        fields = [
            "id",
            "room",
            "created_at",
            "updated_at",
            "status",
            "mode",
            "options",
            "key",
            "is_expired",
            "expired_at",
        ]
        read_only_fields = fields


class BaseValidationOnlySerializer(serializers.Serializer):
    """Base serializer for validation-only operations."""

    def create(self, validated_data):
        """Not implemented as this is a validation-only serializer."""
        raise NotImplementedError(f"{self.__class__.__name__} is validation-only")

    def update(self, instance, validated_data):
        """Not implemented as this is a validation-only serializer."""
        raise NotImplementedError(f"{self.__class__.__name__} is validation-only")


class EncodingConfig(BaseModel):
    """Configuration options for recording encoding.

    The allowed `resolution` and `profile` values are derived at validation time
    from ``settings.RECORDING_ENCODING_AVAILABLE_RESOLUTIONS`` and
    ``settings.RECORDING_ENCODING_AVAILABLE_PROFILES``, so adding a resolution or profile
    to those maps is enough to make it accepted here.

    Attributes:
        resolution: Target video resolution.
        profile: Encoding profile to fps and kbps. When `None`,
        `settings.RECORDING_ENCODING_DEFAULT_PROFILE` applies.
    """

    resolution: str
    profile: str | None = None
    model_config = {"extra": "forbid"}

    @field_validator("resolution")
    @classmethod
    def _validate_resolution(cls, value):
        """Reject resolutions absent from RECORDING_ENCODING_AVAILABLE_RESOLUTIONS."""
        allowed = set(settings.RECORDING_ENCODING_AVAILABLE_RESOLUTIONS)
        if value not in allowed:
            raise ValueError(
                f"Invalid resolution '{value}'. Choose from {sorted(allowed)}."
            )
        return value

    @field_validator("profile")
    @classmethod
    def _validate_profile(cls, value):
        """Reject profiles absent from RECORDING_ENCODING_AVAILABLE_PROFILES."""
        if value is None:
            return None
        allowed = set(settings.RECORDING_ENCODING_AVAILABLE_PROFILES)
        if value not in allowed:
            raise ValueError(
                f"Invalid profile '{value}'. Choose from {sorted(allowed)}."
            )
        return value


class RecordingOptions(BaseModel):
    """Configuration options for recording.

    Attributes:
        language: ISO 639-1 language code compatible with whisperX.
            When `None`, the transcription engine will attempt to
            auto-detect the spoken language.
        transcribe: Whether to transcribe the recorded audio.
            When `None`, falls back to the application default.
        original_mode: The original recording mode before any override.
            Must be one of the valid RecordingModeChoices values when provided.
        collect_metadata: Whether to collect additional metadata during recording.
            When `None`, no metadata are collected.

    """

    language: str | None = None
    transcribe: bool | None = None
    collect_metadata: bool | None = None
    original_mode: Literal["screen_recording", "transcript"] | None = None
    encoding: EncodingConfig | None = None
    model_config = {"extra": "forbid"}


class StartRecordingSerializer(BaseValidationOnlySerializer):
    """Validate start recording requests."""

    mode = serializers.ChoiceField(
        choices=models.RecordingModeChoices.choices,
        required=True,
        error_messages={
            "required": "Recording mode is required.",
            "invalid_choice": "Invalid recording mode. Choose between "
            "screen_recording or transcript.",
        },
    )
    options = SchemaField(
        schema=RecordingOptions | None,
        required=False,
        allow_null=True,
        help_text="Recording options",
    )

    def validate_options(self, value: RecordingOptions):
        """Validate that custom encoding is enabled if encoding options are passed."""
        if (
            value is not None
            and value.encoding is not None
            and not settings.RECORDING_CUSTOM_ENCODING_ENABLED
        ):
            # Per-recording encoding selection is gated by
            # RECORDING_CUSTOM_ENCODING_ENABLED. When disabled, recordings use
            # encoding defined by RECORDING_ENCODING_DEFAULT_RESOLUTION
            # and RECORDING_ENCODING_DEFAULT_PROFILE.
            raise serializers.ValidationError(
                "Per-recording encoding selection is disabled."
            )
        return value


class JoinRoomSerializer(BaseValidationOnlySerializer):
    """Validate the data sent to join a room."""

    username = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=DISPLAY_NAME_MAX_LENGTH,
        validators=[validate_display_name_byte_length],
        help_text="Display name in the room. The default name is used when it "
        "is missing, null or blank.",
    )


class RequestEntrySerializer(BaseValidationOnlySerializer):
    """Validate request entry data."""

    username = serializers.CharField(
        required=True,
        max_length=DISPLAY_NAME_MAX_LENGTH,
        validators=[validate_display_name_byte_length],
    )
    participant_id = serializers.CharField(
        required=False, allow_null=True, max_length=128
    )

    @staticmethod
    def sign_participant_id(participant_id):
        """Sign with Django's SECRET_KEY and a lobby-specific namespace."""
        return signing.Signer(salt="core.lobby.participant").sign(participant_id)

    def validate_participant_id(self, value):
        """Require a valid server signature before looking up a participant."""
        if value is None:
            return None
        try:
            participant_id = signing.Signer(salt="core.lobby.participant").unsign(value)
        except signing.BadSignature as exc:
            raise serializers.ValidationError(
                "Invalid participant credential."
            ) from exc
        return serializers.UUIDField().run_validation(participant_id)


class ParticipantEntrySerializer(BaseValidationOnlySerializer):
    """Validate participant entry decision data."""

    participant_id = serializers.UUIDField(required=True)
    allow_entry = serializers.BooleanField(required=True)


class CreationCallbackSerializer(BaseValidationOnlySerializer):
    """Validate room creation callback data."""

    callback_id = serializers.CharField(required=True)


class RoomInviteSerializer(serializers.Serializer):
    """Validate room invite creation data."""

    emails = serializers.ListField(child=serializers.EmailField(), allow_empty=False)


class BaseParticipantsManagementSerializer(BaseValidationOnlySerializer):
    """Base serializer for participant management operations."""

    participant_identity = serializers.CharField(
        help_text="LiveKit participant identity (matching the user's sub format)"
    )


class MuteParticipantSerializer(BaseParticipantsManagementSerializer):
    """Validate participant muting data."""

    track_sid = serializers.CharField(
        max_length=255, help_text="LiveKit track SID to mute"
    )


class ParticipantRoleSerializer(BaseParticipantsManagementSerializer):
    """Validate an in-meeting role change (promotion/demotion) request."""

    role = serializers.ChoiceField(
        choices=[models.RoleChoices.MEMBER, models.RoleChoices.ADMIN],
        help_text="Target role. Ownership cannot be granted this way.",
    )


TrackSource = Literal["camera", "microphone", "screen_share", "screen_share_audio"]


class RoomConfiguration(BaseModel):
    """Validate room configuration structure.

    Unknown fields are rejected.
    """

    can_publish_sources: list[TrackSource] | None = None
    everyone_can_mute: bool | None = None

    model_config = {"extra": "forbid"}


class ParticipantPermission(BaseModel):
    """Mirror the LiveKit ParticipantPermission protobuf.

    Control what a participant is allowed to publish, subscribe, and do within a room.
    Unknown fields are rejected.
    """

    can_subscribe: bool | None = None
    can_publish: bool | None = None
    can_publish_data: bool | None = None
    can_publish_sources: list[TrackSource] = Field(default_factory=list)
    hidden: bool | None = None
    recorder: bool | None = None
    can_update_metadata: bool | None = None
    agent: bool | None = None
    can_subscribe_metrics: bool | None = None

    model_config = {"extra": "forbid"}

    @field_serializer("can_publish_sources")
    def _serialize_sources(self, sources: list[str]) -> list[str]:
        return [s.upper() for s in sources]


class UpdateParticipantSerializer(BaseParticipantsManagementSerializer):
    """Validate participant update data."""

    metadata = serializers.DictField(
        required=False, allow_null=True, help_text="Participant metadata as JSON object"
    )
    attributes = serializers.DictField(
        required=False,
        allow_null=True,
        help_text="Participant attributes as JSON object",
    )
    permission = SchemaField(
        schema=ParticipantPermission | None,
        required=False,
        allow_null=True,
        help_text="Participant permissions",
    )
    name = serializers.CharField(
        max_length=DISPLAY_NAME_MAX_LENGTH,
        validators=[validate_display_name_byte_length],
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Display name for the participant",
    )

    def validate_permission(self, permission):
        """Validate that the given permission does not include forbidden or unimplemented fields."""

        if permission is None:
            return None

        suspicious_fields = [
            field
            for field in settings.PARTICIPANT_FORBIDDEN_PERMISSION_FIELDS
            if getattr(permission, field) is not None
        ]
        if suspicious_fields:
            raise SuspiciousOperation(
                f"Setting the following participant permissions is not allowed: "
                f"{', '.join(suspicious_fields)}."
            )

        return permission

    def validate(self, attrs):
        """Ensure at least one update field is provided."""
        update_fields = ["metadata", "attributes", "permission", "name"]

        has_update = any(
            field in attrs and attrs[field] is not None and attrs[field] != ""
            for field in update_fields
        )

        if not has_update:
            raise serializers.ValidationError(
                f"At least one of the following fields must be provided: "
                f"{', '.join(update_fields)}."
            )

        return attrs


class ListFileSerializer(serializers.ModelSerializer):
    """Serialize File model for the API."""

    url = serializers.SerializerMethodField(read_only=True)
    creator = UserLightSerializer(read_only=True)
    abilities = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = models.File
        fields = [
            "id",
            "created_at",
            "updated_at",
            "title",
            "type",
            "creator",
            "deleted_at",
            "hard_deleted_at",
            "filename",
            "upload_state",
            "mimetype",
            "size",
            "description",
            "url",
            "abilities",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
            "creator",
            "deleted_at",
            "hard_deleted_at",
            "filename",
            "upload_state",
            "mimetype",
            "size",
            "url",
            "abilities",
        ]

    def get_url(self, obj):
        """Return the URL of the file."""
        if not obj.is_ready:
            return None

        return f"{settings.MEDIA_BASE_URL}{settings.MEDIA_URL}{quote(obj.file_key)}"

    def get_abilities(self, file) -> dict:
        """Return abilities of the logged-in user on the instance."""
        request = self.context.get("request")
        if not request:
            return {}

        return file.get_abilities(request.user)


class FileSerializer(ListFileSerializer):
    """Default serializer File model for the API."""

    def create(self, validated_data):
        raise NotImplementedError("Create method can not be used.")


class CreateFileSerializer(ListFileSerializer):
    """Serializer used to create a new file"""

    title = serializers.CharField(max_length=255, required=False)
    policy = serializers.SerializerMethodField()

    class Meta:
        model = models.File
        fields = [*ListFileSerializer.Meta.fields, "policy"]
        read_only_fields = [
            *(
                field
                for field in ListFileSerializer.Meta.read_only_fields
                if field != "filename"
            ),
            "policy",
        ]

    def get_fields(self):
        """Force the id field to be writable."""
        fields = super().get_fields()
        fields["id"].read_only = False

        return fields

    def validate_id(self, value):
        """Ensure the provided ID does not already exist when creating a new file."""
        request = self.context.get("request")

        # Only check this on POST (creation)
        if request and models.File.objects.filter(id=value).exists():
            raise serializers.ValidationError(
                "A file with this ID already exists. You cannot override it.",
                code="file_create_existing_id",
            )

        return value

    def validate(self, attrs):
        """Validate extension and fill title."""
        # we run the default validation first to make sure the base data in attrs is ok
        attrs = super().validate(attrs)

        filename_root, ext = splitext(attrs["filename"])

        if settings.FILE_UPLOAD_APPLY_RESTRICTIONS:
            config_for_file_type = settings.FILE_UPLOAD_RESTRICTIONS[attrs["type"]]
            if ext.lower() not in config_for_file_type["allowed_extensions"]:
                logger.info(
                    "create_item: file extension not allowed %s for filename %s",
                    ext,
                    attrs["filename"],
                )
                raise serializers.ValidationError(
                    {"filename": _("This file extension is not allowed.")},
                    code="item_create_file_extension_not_allowed",
                )

        # The title will be the filename if not provided
        if not attrs.get("title", None):
            attrs["title"] = filename_root

        return attrs

    def get_policy(self, file):
        """Return the policy to use if the item is a file."""

        if file.upload_state == models.FileUploadStateChoices.READY:
            return None

        return utils.generate_upload_policy(file)

    def update(self, instance, validated_data):
        raise NotImplementedError("Update method can not be used.")


class RaiseHandSerializer(BaseValidationOnlySerializer):
    """Serializer for raising or lowering a participant's hand in a room."""

    raised = serializers.BooleanField()


class ToggleSubtitleSerializer(BaseValidationOnlySerializer):
    """Serializer for showing or hiding subtitles for a participant in a room."""

    enabled = serializers.BooleanField()


class RenameParticipantSerializer(BaseValidationOnlySerializer):
    """Serializer for renaming a participant in a room."""

    name = serializers.CharField(
        min_length=1,
        max_length=DISPLAY_NAME_MAX_LENGTH,
        allow_blank=False,
        validators=[validate_display_name_byte_length],
    )


class ExternalProcessEventSerializer(BaseValidationOnlySerializer):
    """Validate external process event data."""

    job_id = serializers.CharField(required=True)
    # We are not strict on purpose on those fields to avoid
    # useless bad requests
    type = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    status = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class TransitCodeSerializer(BaseValidationOnlySerializer):
    """Validate the single-use transit code sent to the exchange endpoint."""

    code = serializers.CharField(trim_whitespace=True)

    def validate_code(self, value):
        """Reject codes whose length cannot match a generated one."""

        # Calculates urlsafe_b64encode length without padding
        expected_length = (4 * settings.TRANSIT_CODE_NBYTES + 2) // 3

        if len(value) != expected_length:
            raise serializers.ValidationError("Invalid transit code format.")

        return value
