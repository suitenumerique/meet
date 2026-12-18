"""
Declare and configure the models for the Meet core application
# pylint: disable=too-many-lines
"""
# pylint: disable=too-many-lines

import secrets
import uuid
from datetime import datetime, timedelta
from logging import getLogger
from os.path import splitext
from typing import List, Optional

from django.conf import settings
from django.contrib.auth import models as auth_models
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.hashers import identify_hasher
from django.contrib.postgres.fields import ArrayField
from django.core import mail, validators
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.utils import timezone
from django.utils.text import capfirst, slugify
from django.utils.translation import gettext_lazy as _

from lasuite.tools.email import get_domain_from_email
from lasuite.user.managers import UserManager
from lasuite.user.validators import sub_validator
from timezone_field import TimeZoneField

from . import fields, hashers, utils
from .livekit.clusters import (
    LiveKitClusterConfig,
    get_default_livekit_cluster,
    get_livekit_cluster,
)
from .livekit.exceptions import UnknownLiveKitClusterError
from .livekit.specs import LIVEKIT_CLUSTER_NAME_MAX_LENGTH
from .recording.enums import FileExtension

logger = getLogger(__name__)


class RoleChoices(models.TextChoices):
    """Role choices."""

    MEMBER = "member", _("Member")
    ADMIN = "administrator", _("Administrator")
    OWNER = "owner", _("Owner")

    @classmethod
    def check_administrator_role(cls, role):
        """Check if a role is administrator."""
        return role == cls.ADMIN

    @classmethod
    def check_owner_role(cls, role):
        """Check if a role is owner."""
        return role == cls.OWNER


class RecordingStatusChoices(models.TextChoices):
    """Enumeration of possible states for a recording operation."""

    INITIATED = "initiated", _("Initiated")
    ACTIVE = "active", _("Active")
    STOPPED = "stopped", _("Stopped")
    SAVED = "saved", _("Saved")
    ABORTED = "aborted", _("Aborted")
    FAILED = "failed", _("Failed")
    FAILED_TO_START = "failed_to_start", _("Failed to Start")
    FAILED_TO_STOP = "failed_to_stop", _("Failed to Stop")
    NOTIFICATION_SUCCEEDED = "notification_succeeded", _("Notification succeeded")
    EXTERNAL_PROCESS_SUCCESSFUL = (
        "external_process_successful",
        _("External process successful"),
    )
    EXTERNAL_PROCESS_FAILED = "external_process_failed", _("External process failed")

    @classmethod
    def is_final(cls, status):
        """Determine if the recording status represents a final state.

        A final status indicates the recording flow has completed, either
        successfully or unsuccessfully.
        """

        return status in {
            cls.STOPPED,
            cls.SAVED,
            cls.ABORTED,
            cls.FAILED,
            cls.EXTERNAL_PROCESS_SUCCESSFUL,
            cls.EXTERNAL_PROCESS_FAILED,
            cls.FAILED_TO_START,
            cls.FAILED_TO_STOP,
        }

    @classmethod
    def saved_statuses(cls):
        """Return the statuses of a recording whose file users can access."""

        return {
            cls.NOTIFICATION_SUCCEEDED,
            cls.SAVED,
            cls.EXTERNAL_PROCESS_SUCCESSFUL,
            cls.EXTERNAL_PROCESS_FAILED,
        }


class RecordingModeChoices(models.TextChoices):
    """Recording mode choices."""

    SCREEN_RECORDING = "screen_recording", _("SCREEN_RECORDING")
    TRANSCRIPT = "transcript", _("TRANSCRIPT")


class RoomAccessLevel(models.TextChoices):
    """Room access level choices."""

    PUBLIC = "public", _("Public Access")
    TRUSTED = "trusted", _("Trusted Access")
    RESTRICTED = "restricted", _("Restricted Access")


class EncryptionMode(models.TextChoices):
    """Room end-to-end encryption mode choices."""

    NONE = "none", _("No encryption")
    BASIC = "basic", _("Passphrase-in-URL encryption")


class BaseModel(models.Model):
    """
    Serves as an abstract base model for other models, ensuring that records are validated
    before saving as Django doesn't do it by default.

    Includes fields common to all models: a UUID primary key and creation/update timestamps.
    """

    id = models.UUIDField(
        verbose_name=_("id"),
        help_text=_("primary key for the record as UUID"),
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    created_at = models.DateTimeField(
        verbose_name=_("created on"),
        help_text=_("date and time at which a record was created"),
        auto_now_add=True,
        editable=False,
    )
    updated_at = models.DateTimeField(
        verbose_name=_("updated on"),
        help_text=_("date and time at which a record was last updated"),
        auto_now=True,
        editable=False,
    )

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        """Call `full_clean` before saving."""
        self.full_clean()
        super().save(*args, **kwargs)


class User(AbstractBaseUser, BaseModel, auth_models.PermissionsMixin):
    """User model to work with OIDC only authentication."""

    sub = models.CharField(
        _("sub"),
        help_text=_(
            "Optional for pending users; required upon account activation. "
            "255 characters or fewer. Printable ASCII characters only."
        ),
        max_length=255,
        unique=True,
        validators=[sub_validator],
        blank=True,
        null=True,
    )
    email = models.EmailField(_("identity email address"), blank=True, null=True)

    # Unlike the "email" field which stores the email coming from the OIDC token, this field
    # stores the email used by staff users to log in to the admin site
    admin_email = models.EmailField(
        _("admin email address"), unique=True, blank=True, null=True
    )
    full_name = models.CharField(_("full name"), max_length=100, null=True, blank=True)
    short_name = models.CharField(
        _("short name"), max_length=100, null=True, blank=True
    )
    language = models.CharField(
        max_length=10,
        choices=settings.LANGUAGES,
        default=settings.LANGUAGE_CODE,
        verbose_name=_("language"),
        help_text=_("The language in which the user wants to see the interface."),
    )
    timezone = TimeZoneField(
        choices_display="WITH_GMT_OFFSET",
        use_pytz=False,
        default=settings.TIME_ZONE,
        help_text=_("The timezone in which the user wants to see times."),
    )
    default_room_access_level = models.CharField(
        max_length=50,
        choices=RoomAccessLevel.choices,
        blank=True,
        null=True,
        verbose_name=_("default room access level"),
        help_text=_(
            "Access level applied by default to new rooms created by this user. "
            "When empty, the instance default is used."
        ),
    )
    default_room_configuration = models.JSONField(
        blank=True,
        default=dict,
        verbose_name=_("default room configuration"),
        help_text=_(
            "Configurations applied by default to new rooms created by this user."
        ),
    )
    default_room_encryption_mode = models.CharField(
        max_length=20,
        choices=EncryptionMode.choices,
        default=EncryptionMode.NONE,
        verbose_name=_("default room encryption mode"),
        help_text=_(
            "Encryption mode applied by default to new rooms created by this user."
        ),
    )
    is_device = models.BooleanField(
        _("device"),
        default=False,
        help_text=_("Whether the user is a device or a real user."),
    )
    is_staff = models.BooleanField(
        _("staff status"),
        default=False,
        help_text=_("Whether the user can log into this admin site."),
    )
    is_active = models.BooleanField(
        _("active"),
        default=True,
        help_text=_(
            "Whether this user should be treated as active. "
            "Unselect this instead of deleting accounts."
        ),
    )

    objects = UserManager()

    USERNAME_FIELD = "admin_email"
    REQUIRED_FIELDS = []

    class Meta:
        db_table = "meet_user"
        ordering = ("-created_at",)
        verbose_name = _("user")
        verbose_name_plural = _("users")
        constraints = [
            models.UniqueConstraint(
                models.functions.Lower("email"),
                condition=models.Q(sub__isnull=True),
                name="unique_email_when_sub_is_null",
            )
        ]
        indexes = [
            models.Index(fields=["email"], name="user_email_idx"),
        ]

    def __str__(self):
        return self.email or self.admin_email or str(self.id)

    def save(self, *args, **kwargs):
        """Store the email normalized, and a blank one as NULL, even on a partial save."""
        email = utils.normalize_email(self.email) or None
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and email != self.email:
            kwargs["update_fields"] = {*update_fields, "email"}
        self.email = email
        super().save(*args, **kwargs)

    def email_user(self, subject, message, from_email=None, **kwargs):
        """Email this user."""
        if not self.email:
            raise ValueError("User has no email address.")
        mail.send_mail(subject, message, from_email, [self.email], **kwargs)

    def get_teams(self):
        """
        Get list of teams in which the user is, as a list of strings.
        Must be cached if retrieved remotely.
        """
        return []


def get_resource_roles(resource: models.Model, user: User) -> List[str]:
    """
    Get all roles assigned to a user for a specific resource, including team-based roles.

    Args:
        resource: The resource to check permissions for
        user: The user to get roles for

    Returns:
        List of role strings assigned to the user
    """
    if not user.is_authenticated:
        return []

    # Use pre-annotated roles if available from viewset optimization
    if hasattr(resource, "user_roles"):
        return resource.user_roles or []

    try:
        return list(
            resource.accesses.filter_user(user)
            .values_list("role", flat=True)
            .distinct()
        )
    except (IndexError, models.ObjectDoesNotExist):
        return []


class Resource(BaseModel):
    """Model to define access control"""

    users = models.ManyToManyField(
        User,
        through="ResourceAccess",
        through_fields=("resource", "user"),
        related_name="resources",
    )

    class Meta:
        db_table = "meet_resource"
        verbose_name = _("Resource")
        verbose_name_plural = _("Resources")

    def __str__(self):
        try:
            return self.name
        except AttributeError:
            return f"Resource {self.id!s}"

    def get_role(self, user):
        """
        Determine the role of a given user in this resource.
        """
        if not user or not user.is_authenticated:
            return None

        role = None
        for access in self.accesses.filter(user=user):
            if access.role == RoleChoices.OWNER:
                return RoleChoices.OWNER
            if access.role == RoleChoices.ADMIN:
                role = RoleChoices.ADMIN
            if access.role == RoleChoices.MEMBER and role != RoleChoices.ADMIN:
                role = RoleChoices.MEMBER
        return role

    def has_any_role(self, user):
        """Check if a user has any role on the resource."""
        return self.get_role(user) is not None

    def is_administrator_or_owner(self, user):
        """
        Check if a user is administrator or owner of the resource."""
        role = self.get_role(user)
        return RoleChoices.check_administrator_role(
            role
        ) or RoleChoices.check_owner_role(role)

    def is_owner(self, user):
        """Check if a user is owner of the resource."""
        return RoleChoices.check_owner_role(self.get_role(user))


class ResourceAccess(BaseModel):
    """Link table between resources and users"""

    resource = models.ForeignKey(
        Resource,
        on_delete=models.CASCADE,
        related_name="accesses",
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="accesses")
    role = models.CharField(
        max_length=20, choices=RoleChoices.choices, default=RoleChoices.MEMBER
    )

    class Meta:
        db_table = "meet_resource_access"
        ordering = ("-created_at",)
        verbose_name = _("Resource access")
        verbose_name_plural = _("Resource accesses")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "resource"],
                name="resource_access_unique_user_resource",
                violation_error_message=_(
                    "Resource access with this User and Resource already exists."
                ),
            ),
        ]

    def __str__(self):
        role = capfirst(self.get_role_display())
        try:
            resource = self.resource.name
        except AttributeError:
            resource = f"resource {self.resource_id!s}"

        return f"{role:s} role for {self.user!s} on {resource:s}"

    def save(self, *args, **kwargs):
        """Make sure we keep at least one owner for the resource."""
        if self.pk and self.role != RoleChoices.OWNER:
            accesses = self._meta.model.objects.filter(
                resource=self.resource, role=RoleChoices.OWNER
            ).only("pk")
            if len(accesses) == 1 and accesses[0].pk == self.pk:
                raise PermissionDenied("A resource should keep at least one owner.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Disallow deleting the last of the Mohicans."""
        if (
            self.role == RoleChoices.OWNER
            and self._meta.model.objects.filter(
                resource=self.resource, role=RoleChoices.OWNER
            ).count()
            == 1
        ):
            raise PermissionDenied("A resource should keep at least one owner.")
        return super().delete(*args, **kwargs)


class RoomQuerySet(models.QuerySet):
    """QuerySet exposing the room lifecycle filters."""

    def active(self):
        """Rooms that have not been soft deleted."""
        return self.filter(deleted_at__isnull=True)

    def deleted(self):
        """Rooms that have been soft deleted."""
        return self.filter(deleted_at__isnull=False)


class RoomManager(models.Manager.from_queryset(RoomQuerySet)):
    """Manager hiding soft-deleted rooms, exposed as ``Room.objects``.

    It is deliberately not the model's default manager: Django relies on
    ``_default_manager`` for unique validation, which must see deleted rooms as
    they still guard their slug and pin code. Other object relations (e.g.
    ``recording.room``) go through the base manager and still resolve deleted
    rooms, which keeps recordings and their notifications working.
    """

    def get_queryset(self):
        """Exclude soft-deleted rooms."""
        return super().get_queryset().active()


class Room(Resource):
    """Model for one room"""

    name = models.CharField(max_length=500)
    resource = models.OneToOneField(
        Resource,
        on_delete=models.CASCADE,
        parent_link=True,
        primary_key=True,
    )
    slug = models.SlugField(max_length=100, blank=True, null=True, unique=True)
    access_level = models.CharField(
        max_length=50,
        choices=RoomAccessLevel.choices,
        default=settings.RESOURCE_DEFAULT_ACCESS_LEVEL,
    )
    encryption_mode = models.CharField(
        max_length=20,
        choices=EncryptionMode.choices,
        default=EncryptionMode.NONE,
        verbose_name=_("Encryption mode"),
        help_text=_("End-to-end encryption mode of the room."),
    )
    # Public configuration exposed to any room participant via the API
    configuration = models.JSONField(
        blank=True,
        default=dict,
        verbose_name=_("Visio room configuration"),
        help_text=_("Values for Visio parameters to configure the room."),
    )
    deleted_at = models.DateTimeField(null=True, blank=True)
    pin_code = models.CharField(
        max_length=None,
        unique=True,
        blank=True,
        null=True,
        verbose_name=_("Room PIN code"),
        help_text=_("Unique n-digit code that identifies this room in telephony mode."),
    )
    last_started_at = models.DateTimeField(
        verbose_name=_("last started at"),
        help_text=_("date and time at which the room was last started"),
        blank=True,
        null=True,
        editable=False,
    )

    # Managers
    objects = RoomManager()
    all_objects = models.Manager.from_queryset(RoomQuerySet)()

    class Meta:
        db_table = "meet_room"
        default_manager_name = "all_objects"
        ordering = ("name",)
        verbose_name = _("Room")
        verbose_name_plural = _("Rooms")

    def __str__(self):
        return capfirst(self.name)

    def save(self, *args, **kwargs):
        """Generate a unique n-digit pin code for new rooms."""

        # Roomkit devices also join by PIN, so a PIN is needed as soon as
        # either integration is enabled.
        if (
            (settings.ROOM_TELEPHONY_ENABLED or settings.ROOMKIT_ENABLED)
            and not self.pk
            and not self.pin_code
        ):
            self.pin_code = self.generate_unique_pin_code(
                length=settings.ROOM_TELEPHONY_PIN_LENGTH
            )
        super().save(*args, **kwargs)

    @property
    def is_deleted(self):
        """Whether the room has been soft deleted."""
        return self.deleted_at is not None

    def soft_delete(self):
        """Soft delete the room.

        The room is hidden from the default manager making it impossible to
        list, join or update.
        """
        deleted_at = timezone.now()

        updated = Room.all_objects.filter(pk=self.pk, deleted_at__isnull=True).update(
            deleted_at=deleted_at
        )

        if not updated:
            raise RuntimeError("This room is already deleted.")

        self.deleted_at = deleted_at

    def clean_fields(self, exclude=None):
        """
        Automatically generate the slug from the name and make sure it does not look like a UUID.

        We don't want any overlapping between the `slug` and the `id` fields because they can
        both be used to get a room detail view on the API.
        """
        self.slug = slugify(self.name)
        try:
            uuid.UUID(self.slug)
        except ValueError:
            pass
        else:
            raise ValidationError({"name": f'Room name "{self.name:s}" is reserved.'})

        super().clean_fields(exclude=exclude)

    @property
    def is_public(self):
        """Check if a room is public"""
        return self.access_level == RoomAccessLevel.PUBLIC

    @property
    def is_encrypted(self):
        """Check if a room is end-to-end encrypted"""
        return self.encryption_mode != EncryptionMode.NONE

    # The features below need the server to read the media of the room, which
    # it cannot do once the room is encrypted.

    @property
    def is_recording_available(self):
        """Check if a room can be recorded"""
        return settings.RECORDING_ENABLE and not self.is_encrypted

    @property
    def is_subtitle_available(self):
        """Check if a room can be subtitled"""
        return settings.ROOM_SUBTITLE_ENABLED and not self.is_encrypted

    @property
    def is_sip_available(self):
        """Check if a room can be joined from a SIP device, a phone or a Roomkit"""
        return (
            settings.ROOM_TELEPHONY_ENABLED or settings.ROOMKIT_ENABLED
        ) and not self.is_encrypted

    @property
    def is_telephony_available(self):
        """Check if a room can be joined by phone"""
        return settings.ROOM_TELEPHONY_ENABLED and not self.is_encrypted

    @staticmethod
    def generate_unique_pin_code(length):
        """Generate a unique n-digit PIN code"""

        if length < 4:
            raise ValueError(
                "PIN code length must be at least 4 digits for minimal security"
            )

        max_value = 10**length

        for _ in range(settings.ROOM_TELEPHONY_PIN_MAX_RETRIES):
            pin_code = str(secrets.randbelow(max_value)).zfill(length)
            if not Room.all_objects.filter(pin_code=pin_code).exists():
                return pin_code

        # Log a warning as a temporary measure until backend observability is implemented.
        logger.warning(
            "Failed to generate unique PIN code of length %s after %s attempts",
            length,
            settings.ROOM_TELEPHONY_PIN_MAX_RETRIES,
        )

        return None


class BaseAccessManager(models.Manager):
    """Base manager for handling resource access control."""

    def filter_user(self, user):
        """Filter accesses for a given user, including both direct and team-based access."""
        return self.filter(models.Q(user=user) | models.Q(team__in=user.get_teams()))


class BaseAccess(BaseModel):
    """Base model for accesses to handle resources."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    team = models.CharField(max_length=100, blank=True)
    role = models.CharField(
        max_length=20, choices=RoleChoices.choices, default=RoleChoices.MEMBER
    )

    objects = BaseAccessManager()

    class Meta:
        abstract = True

    def _get_abilities(self, resource, user):
        """
        Compute and return abilities for a given user taking into account
        the current state of the object.
        """

        roles = get_resource_roles(resource, user)

        is_owner = RoleChoices.OWNER in roles
        has_privileges = is_owner or RoleChoices.ADMIN in roles

        # Default values for unprivileged users
        set_role_to = set()
        can_delete = False

        # Special handling when modifying an owner's access
        if self.role == RoleChoices.OWNER:
            # Prevent orphaning the resource
            can_delete = (
                is_owner
                and resource.accesses.filter(role=RoleChoices.OWNER).count() > 1
            )
            if can_delete:
                set_role_to = {RoleChoices.ADMIN, RoleChoices.OWNER, RoleChoices.MEMBER}
        elif has_privileges:
            can_delete = True
            set_role_to = {RoleChoices.ADMIN, RoleChoices.MEMBER}
            if is_owner:
                set_role_to.add(RoleChoices.OWNER)

        # Remove the current role as we don't want to propose it as an option
        set_role_to.discard(self.role)

        return {
            "destroy": can_delete,
            "update": bool(set_role_to),
            "partial_update": bool(set_role_to),
            "retrieve": bool(roles),
            "set_role_to": sorted(r.value for r in set_role_to),
        }


class Recording(BaseModel):
    """Model for recordings that take place in a room.

     Recording Status Flow:
    1. INITIATED: Initial state when recording is requested
    2. ACTIVE: Recording is currently in progress
    3. STOPPED: Recording has been stopped by user/system
    4. SAVED: Recording has been successfully processed and stored
    4. NOTIFICATION_SUCCEEDED: External service has been notified of this recording

    Error States:
    - FAILED: Egress failed mid-recording
    - FAILED_TO_START: Worker failed to initialize recording
    - FAILED_TO_STOP: Worker failed during stop operation
    - ABORTED: Recording was terminated before completion

    Warning: Worker failures may lead to database inconsistency between the actual
    recording state and its status in the database.
    """

    room = models.ForeignKey(
        Room,
        on_delete=models.CASCADE,
        related_name="recordings",
        verbose_name=_("Room"),
    )
    status = models.CharField(
        max_length=50,
        choices=RecordingStatusChoices.choices,
        default=RecordingStatusChoices.INITIATED,
    )
    worker_id = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name=_("Worker ID"),
        help_text=_(
            "Enter an identifier for the worker recording."
            "This ID is retained even when the worker stops, allowing for easy tracking."
        ),
    )
    mode = models.CharField(
        max_length=20,
        choices=RecordingModeChoices.choices,
        default=RecordingModeChoices.SCREEN_RECORDING,
        verbose_name=_("Recording mode"),
        help_text=_("Defines the mode of recording being called."),
    )
    options = models.JSONField(
        blank=True,
        default=dict,
        verbose_name=_("Recording options"),
        help_text=_("Recording options"),
    )
    external_process_id = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        unique=True,
        verbose_name=_("External Process ID"),
        help_text=_("ID of the external process associated with the recording."),
    )
    livekit_cluster = models.CharField(
        max_length=LIVEKIT_CLUSTER_NAME_MAX_LENGTH,
        blank=True,
        default="",
        db_default="",
        verbose_name=_("LiveKit cluster"),
        help_text=_(
            "Name of the LiveKit cluster recording the room, the default "
            "cluster when empty."
        ),
    )

    class Meta:
        db_table = "meet_recording"
        ordering = ("-created_at",)
        verbose_name = _("Recording")
        verbose_name_plural = _("Recordings")
        constraints = [
            models.UniqueConstraint(
                fields=["room"],
                condition=models.Q(
                    status__in=[
                        RecordingStatusChoices.ACTIVE,
                        RecordingStatusChoices.INITIATED,
                    ]
                ),
                name="unique_initiated_or_active_recording_per_room",
            )
        ]

    def __str__(self):
        return f"Recording {self.id} ({self.status})"

    def get_abilities(self, user):
        """Compute and return abilities for a given user on the recording."""

        roles = set(get_resource_roles(self, user))

        is_owner_or_admin = bool(
            roles.intersection({RoleChoices.OWNER, RoleChoices.ADMIN})
        )

        is_final_status = RecordingStatusChoices.is_final(self.status)

        return {
            "destroy": is_owner_or_admin and is_final_status,
            "partial_update": False,
            "retrieve": bool(roles),
            "stop": is_owner_or_admin and not is_final_status,
            "update": False,
        }

    def grant_initial_accesses(self, starter):
        """Grant the starter and the room's owners/administrators access to the recording.

        The starter's access is created first, so it is the oldest one: the
        transcript summary, which goes to a single user, is sent to them.

        Room roles are copied when the recording starts: later changes to the
        room's accesses do not affect existing recordings.
        """
        room_privileged_user_ids = set(
            self.room.accesses.filter(
                role__in=[RoleChoices.OWNER, RoleChoices.ADMIN]
            ).values_list("user_id", flat=True)
        )
        starter_is_privileged = starter.id in room_privileged_user_ids
        room_privileged_user_ids.discard(starter.id)

        RecordingAccess.objects.create(
            user=starter,
            role=RoleChoices.OWNER if starter_is_privileged else RoleChoices.MEMBER,
            recording=self,
        )
        RecordingAccess.objects.bulk_create(
            RecordingAccess(user_id=user_id, role=RoleChoices.OWNER, recording=self)
            for user_id in room_privileged_user_ids
        )

    def get_livekit_cluster(self) -> LiveKitClusterConfig:
        """Return the LiveKit cluster recording the room.

        It is the cluster the room was placed on when the recording started,
        wherever the room was placed since. A recording naming no cluster, as
        one started before recordings kept theirs, is on the default cluster.
        So is a recording on a cluster no longer registered, which is logged.
        """
        if not self.livekit_cluster:
            return get_default_livekit_cluster()

        try:
            return get_livekit_cluster(self.livekit_cluster)
        except UnknownLiveKitClusterError:
            cluster = get_default_livekit_cluster()
            logger.warning(
                "Recording %s is on LiveKit cluster %s, which is not registered: "
                "managing it on the default cluster %s",
                self.id,
                self.livekit_cluster,
                cluster.name,
            )
            return cluster

    def is_savable(self) -> bool:
        """Determine if the recording can be saved based on its current status."""

        return self.status in {
            RecordingStatusChoices.ACTIVE,
            RecordingStatusChoices.STOPPED,
        }

    @property
    def is_saved(self) -> bool:
        """Check if the recording is in a saved state."""
        return self.status in RecordingStatusChoices.saved_statuses()

    @property
    def requested_mode(self) -> str:
        """Return the mode the user asked for.

        A transcript started with a screen capture is stored as a screen
        recording, which keeps the transcript as its original mode.
        """
        return (self.options or {}).get("original_mode") or self.mode

    @property
    def room_slug(self) -> str:
        """Return the slug of the room the recording was made in."""
        return self.room.slug

    @property
    def is_transcribed(self) -> bool:
        """Tell whether the recording is sent to the summary service."""
        return self.mode == RecordingModeChoices.TRANSCRIPT or bool(
            (self.options or {}).get("transcribe", False)
        )

    @property
    def extension(self):
        """Get recording extension based on its mode."""
        extensions = {
            RecordingModeChoices.TRANSCRIPT: FileExtension.OGG.value,
            RecordingModeChoices.SCREEN_RECORDING: FileExtension.MP4.value,
        }
        return extensions.get(self.mode, FileExtension.MP4.value)

    @property
    def key(self):
        """Generate the file key based on recording mode."""

        return f"{settings.RECORDING_OUTPUT_FOLDER}/{self.id}.{self.extension}"

    @property
    def expired_at(self) -> Optional[datetime]:
        """
        Calculate the expiration date based on created_at and RECORDING_EXPIRATION_DAYS.
        Returns None if no expiration is configured.

        Note: This is a naive and imperfect implementation since recordings are actually
        saved to the bucket after created_at timestamp is set. The actual expiration
        will be determined by the bucket lifecycle policy which operates on the object's
        timestamp in the storage system, not this value.
        """

        if not settings.RECORDING_EXPIRATION_DAYS:
            return None

        return self.created_at + timedelta(days=settings.RECORDING_EXPIRATION_DAYS)

    @property
    def is_expired(self) -> bool:
        """
        Determine if the recording has expired by comparing expired_at with current UTC time.
        Returns False if no expiration is configured or if expiration date is in the future.
        """
        if not self.expired_at:
            return False

        return self.expired_at < timezone.now()


class RecordingAccess(BaseAccess):
    """Relation model to give access to a recording for a user or a team with a role."""

    recording = models.ForeignKey(
        Recording,
        on_delete=models.CASCADE,
        related_name="accesses",
    )

    class Meta:
        db_table = "meet_recording_access"
        ordering = ("-created_at",)
        verbose_name = _("Recording/user relation")
        verbose_name_plural = _("Recording/user relations")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "recording"],
                condition=models.Q(user__isnull=False),  # Exclude null users
                name="unique_recording_user",
                violation_error_message=_("This user is already in this recording."),
            ),
            models.UniqueConstraint(
                fields=["team", "recording"],
                condition=models.Q(team__gt=""),  # Exclude empty string teams
                name="unique_recording_team",
                violation_error_message=_("This team is already in this recording."),
            ),
            models.CheckConstraint(
                condition=models.Q(user__isnull=False, team="")
                | models.Q(user__isnull=True, team__gt=""),
                name="check_recording_access_either_user_or_team",
                violation_error_message=_("Either user or team must be set, not both."),
            ),
        ]

    def __str__(self):
        return f"{self.user!s} is {self.role:s} in {self.recording!s}"

    def get_abilities(self, user):
        """
        Compute and return abilities for a given user on the recording access.
        """
        return self._get_abilities(self.recording, user)


class ApplicationScope(models.TextChoices):
    """Available permission scopes for application operations."""

    ROOMS_CREATE = "rooms:create", _("Create rooms")
    ROOMS_LIST = "rooms:list", _("List rooms")
    ROOMS_RETRIEVE = "rooms:retrieve", _("Retrieve room details")
    ROOMS_UPDATE = "rooms:update", _("Update rooms")
    ROOMS_DELETE = "rooms:delete", _("Delete rooms")
    USERS_SESSION = "users:session", _("Create user session tokens")


class Application(BaseModel):
    """External application for API authentication and authorization.

    Represents a third-party integration or automated system that accesses
    the API using OAuth2-style client credentials (client_id/client_secret).
    Supports scoped permissions and optional domain restrictions for delegation.
    """

    name = models.CharField(
        max_length=255,
        verbose_name=_("Application name"),
        help_text=_("Descriptive name for this application."),
    )
    is_active = models.BooleanField(default=True)
    client_id = models.CharField(
        max_length=100, unique=True, default=utils.generate_client_id
    )
    client_secret = fields.SecretField(
        max_length=255,
        blank=True,
        default=utils.generate_client_secret,
        help_text=_("Hashed on Save. Copy it now if this is a new secret."),
    )
    client_secret_sha256 = models.CharField(
        max_length=255, null=True, blank=True, editable=False
    )
    scopes = ArrayField(
        models.CharField(max_length=50, choices=ApplicationScope.choices),
        default=list,
        blank=True,
    )

    class Meta:
        db_table = "meet_application"
        ordering = ("-created_at",)
        verbose_name = _("Application")
        verbose_name_plural = _("Applications")

    def __str__(self):
        return f"{self.name!s}"

    def save(self, *args, **kwargs):
        """Populate the fast hash on creation when the raw secret is available."""
        if self._state.adding:
            # Prevent hashing an existing hash instead of the original secret
            try:
                if not hashers.CLIENT_SECRET_HASH_PATTERN.fullmatch(self.client_secret):
                    identify_hasher(self.client_secret)
            except ValueError:
                # SecretField.pre_save hashes the legacy field after this method
                self.client_secret_sha256 = hashers.hash_client_secret(
                    self.client_secret
                )

        return super().save(*args, **kwargs)

    def rotate_client_secret(self):
        """Persist a new generated secret and return its raw value to the caller.

        This is the only supported rotation path while both credential fields coexist.
        Direct writes may leave a stale fast hash that still accepts the revoked secret,
        while saving a stale instance may restore previous credentials.

        This transitional risk is accepted until the legacy field is removed
        and rotation writes only the fast hash.
        """
        secret = utils.generate_client_secret()
        self.client_secret = secret
        self.client_secret_sha256 = hashers.hash_client_secret(secret)
        self.save(update_fields=["client_secret", "client_secret_sha256"])
        return secret

    def check_client_secret(self, raw_secret):
        """Verify the secret and lazily populate its fast hash for future logins."""
        if self.client_secret_sha256 is not None:
            return hashers.verify_client_secret(raw_secret, self.client_secret_sha256)

        original_hash = self.client_secret
        if not hashers.verify_client_secret(raw_secret, original_hash):
            return False

        encoded = hashers.hash_client_secret(raw_secret)
        updated = Application.objects.filter(
            pk=self.pk, client_secret=original_hash, client_secret_sha256__isnull=True
        ).update(client_secret_sha256=encoded)

        if updated:
            self.client_secret_sha256 = encoded
            return True

        try:
            self.refresh_from_db()
        except Application.DoesNotExist:
            return False

        current_hash = self.client_secret_sha256 or self.client_secret
        return hashers.verify_client_secret(raw_secret, current_hash)

    def can_delegate_email(self, email):
        """Check if this application can delegate the given email."""

        allowed_domains = {d.domain for d in self.allowed_domains.all()}
        if not allowed_domains:
            return True  # No domain restrictions

        domain = get_domain_from_email(email)
        return bool(domain) and domain.lower() in allowed_domains

    @classmethod
    def has_active_scope(cls, client_id, scope) -> bool:
        """Check that an active application holds a scope."""
        if not client_id or not scope:
            return False

        return cls.objects.filter(
            client_id=client_id,
            is_active=True,
            scopes__contains=[scope],
        ).exists()


class ApplicationDomain(BaseModel):
    """Domain authorized for application delegation."""

    domain = models.CharField(
        max_length=253,  # Max domain length per RFC 1035
        validators=[
            validators.DomainNameValidator(
                accept_idna=False,
                message=_("Enter a valid domain"),
            )
        ],
        verbose_name=_("Domain"),
        help_text=_("Email domain this application can act on behalf of."),
    )

    application = models.ForeignKey(
        "Application",
        on_delete=models.CASCADE,
        related_name="allowed_domains",
    )

    class Meta:
        db_table = "meet_application_domain"
        ordering = ("domain",)
        verbose_name = _("Application domain")
        verbose_name_plural = _("Application domains")
        unique_together = [("application", "domain")]

    def __str__(self):
        """Return string representation of the domain."""

        return self.domain

    def save(self, *args, **kwargs):
        """Save the domain after normalizing to lowercase."""

        self.domain = self.domain.lower().strip()
        super().save(*args, **kwargs)


class FileUploadStateChoices(models.TextChoices):
    """Possible states of a file."""

    PENDING = "pending", _("Pending")
    ANALYZING = "analyzing", _("Analyzing")
    # Commented out for now, as we may need this when we implement the malware detection logic.
    # SUSPICIOUS = "suspicious", _("Suspicious")
    # FILE_TOO_LARGE_TO_ANALYZE = (
    #     "file_too_large_to_analyze",
    #     _("File too large to analyze"),
    # )
    READY = "ready", _("Ready")


class FileTypeChoices(models.TextChoices):
    """Defines the possible types of a file."""

    BACKGROUND_IMAGE = "background_image", _("Background image")


class File(BaseModel):
    """File uploaded by a user."""

    type = models.CharField(
        max_length=25,
        choices=FileTypeChoices.choices,
        null=False,
        blank=False,
    )
    title = models.CharField(_("title"), max_length=255)
    creator = models.ForeignKey(
        User,
        on_delete=models.RESTRICT,
        related_name="files_created",
        blank=True,
        null=True,
    )
    deleted_at = models.DateTimeField(null=True, blank=True)
    hard_deleted_at = models.DateTimeField(null=True, blank=True)

    filename = models.CharField(max_length=255, null=False, blank=False)

    upload_state = models.CharField(
        max_length=25,
        choices=FileUploadStateChoices.choices,
    )
    mimetype = models.CharField(max_length=255, null=True, blank=True)
    size = models.BigIntegerField(null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    malware_detection_info = models.JSONField(
        null=True,
        blank=True,
        default=dict,
        help_text=_("Malware detection info when the analysis status is unsafe."),
    )

    class Meta:
        db_table = "file"
        verbose_name = _("File")
        verbose_name_plural = _("Files")
        ordering = ("created_at",)
        indexes = [
            models.Index(fields=["creator", "type", "-created_at"]),
        ]

    def __str__(self):
        return str(self.title)

    def save(self, *args, **kwargs):
        """Set the upload state to pending if it's the first save and it's a file."""

        if self.created_at is None:
            self.upload_state = FileUploadStateChoices.PENDING

        return super().save(*args, **kwargs)

    def delete(self, using=None, keep_parents=False):
        if self.deleted_at is None:
            raise RuntimeError("The file must be soft deleted before being deleted.")

        return super().delete(using, keep_parents)

    @property
    def is_ready(self):
        """Return whether the file is in a ready upload state"""
        return self.upload_state == FileUploadStateChoices.READY

    @property
    def extension(self):
        """Return the extension related to the filename."""
        if self.filename is None:
            raise RuntimeError(
                "The file must have a filename to compute its extension."
            )

        _, extension = splitext(self.filename)

        if extension:
            return extension.lstrip(".")

        return None

    @property
    def key_base(self):
        """Key base of the location where the file is stored in object storage."""
        if not self.pk:
            raise RuntimeError(
                "The file instance must be saved before requesting a storage key."
            )

        return f"{settings.FILE_UPLOAD_PATH}/{self.pk!s}"

    @property
    def temporary_key_base(self):
        """Temporary key base used while upload is still pending."""
        if not self.pk:
            raise RuntimeError(
                "The file instance must be saved before requesting a storage key."
            )

        return f"{settings.FILE_UPLOAD_TMP_PATH}/{self.pk!s}"

    @property
    def file_key(self):
        """Key used to store the file in object storage."""
        _, extension = splitext(self.filename)
        # We store only the extension in the storage system to avoid
        # leaking Personal Information in logs, etc.
        return f"{self.key_base}{extension!s}"

    @property
    def temporary_file_key(self):
        """Temporary key used to upload the file before it is finalized."""
        _, extension = splitext(self.filename)
        return f"{self.temporary_key_base}{extension!s}"

    def get_abilities(self, user):
        """
        Compute and return abilities for a given user on the file.
        """
        # Characteristics that are based only on specific access
        is_creator = user == self.creator
        retrieve = is_creator
        is_deleted = self.deleted_at is not None
        can_update = is_creator and not is_deleted and user.is_authenticated
        can_hard_delete = is_creator and user.is_authenticated
        can_destroy = can_hard_delete and not is_deleted

        return {
            "destroy": can_destroy,
            "hard_delete": can_hard_delete,
            "retrieve": retrieve,
            "media_auth": retrieve and not is_deleted,
            "partial_update": can_update,
            "update": can_update,
            "upload_ended": can_update and user.is_authenticated,
        }

    @transaction.atomic
    def soft_delete(self):
        """
        Soft delete the file.
        We still keep the .delete() method untouched for programmatic purposes.
        """
        if self.deleted_at:
            raise RuntimeError("This file is already deleted.")

        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at"])

    def hard_delete(self):
        """
        Hard delete the file.
        We still keep the .delete() method untouched for programmatic purposes.
        """
        if self.hard_deleted_at:
            raise ValidationError(
                {
                    "hard_deleted_at": ValidationError(
                        _("This file is already hard deleted."),
                        code="file_hard_delete_already_effective",
                    )
                }
            )

        if self.deleted_at is None:
            raise ValidationError(
                {
                    "hard_deleted_at": ValidationError(
                        _("To hard delete a file, it must first be soft deleted."),
                        code="file_hard_delete_should_soft_delete_first",
                    )
                }
            )

        self.hard_deleted_at = timezone.now()
        self.save(update_fields=["hard_deleted_at"])


class Placement(BaseModel):
    """The record that a LiveKit room lives on a given LiveKit cluster."""

    room_name = models.CharField(
        max_length=255,
        unique=True,
        verbose_name=_("LiveKit room name"),
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="placements",
        verbose_name=_("Room"),
    )
    cluster = models.CharField(
        max_length=LIVEKIT_CLUSTER_NAME_MAX_LENGTH,
        db_index=True,
        verbose_name=_("LiveKit cluster"),
        help_text=_("Name of the LiveKit cluster the LiveKit room lives on."),
    )
    sid = models.CharField(
        max_length=63,
        blank=True,
        default="",
        verbose_name=_("LiveKit room SID"),
        help_text=_("SID of the LiveKit room on its cluster, empty until known."),
    )
    epoch = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Epoch"),
        help_text=_("Incremented on every relocation."),
    )
    previous_cluster = models.CharField(
        max_length=LIVEKIT_CLUSTER_NAME_MAX_LENGTH,
        blank=True,
        default="",
        verbose_name=_("Previous LiveKit cluster"),
        help_text=_("Name of the LiveKit cluster the room was last relocated from."),
    )
    relocated_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Relocated at"),
        help_text=_("Date and time at which the room was last relocated."),
    )
    absent_since = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Absent since"),
        help_text=_(
            "Date and time since which the LiveKit room is missing from its cluster."
        ),
    )

    class Meta:
        db_table = "meet_placement"
        verbose_name = _("Placement")
        verbose_name_plural = _("Placements")

    def __str__(self):
        return f"{self.room_name} on {self.cluster}"
