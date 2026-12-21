"""Serializers for breakout sessions."""

# pylint: disable=abstract-method

from django.utils.translation import gettext_lazy as _

from rest_framework import serializers

from core import models
from core.api.serializers import BaseValidationOnlySerializer

# Every assignment is a row and an entry of the metadata every browser receives.
MAX_PARTICIPANTS = 1000


class BreakoutAssignmentSerializer(serializers.ModelSerializer):
    """A participant assigned to a breakout room."""

    class Meta:
        model = models.BreakoutAssignment
        fields = ["identity"]


class BreakoutRoomSerializer(serializers.ModelSerializer):
    """A breakout room with the participants assigned to it."""

    participants = BreakoutAssignmentSerializer(
        source="assignments", many=True, read_only=True
    )

    class Meta:
        model = models.BreakoutRoom
        fields = ["id", "name", "participants"]


class BreakoutSessionSerializer(serializers.ModelSerializer):
    """A breakout session with its rooms."""

    rooms = BreakoutRoomSerializer(many=True, read_only=True)

    class Meta:
        model = models.BreakoutSession
        fields = ["id", "is_active", "created_at", "rooms"]


class ParticipantInputSerializer(BaseValidationOnlySerializer):
    """A participant the host assigns."""

    identity = serializers.CharField(max_length=255, trim_whitespace=False)


class MoveParticipantSerializer(ParticipantInputSerializer):
    """A participant the host sends to the room at a position, or to the main room."""

    room = serializers.IntegerField(min_value=0, allow_null=True)


class RoomInputSerializer(BaseValidationOnlySerializer):
    """A breakout room the host opens."""

    name = serializers.CharField(max_length=200)
    participants = ParticipantInputSerializer(many=True)


class OpenBreakoutSessionSerializer(BaseValidationOnlySerializer):
    """The host's split: 2 to 20 rooms, each participant in one of them."""

    rooms = RoomInputSerializer(many=True, min_length=2, max_length=20)
    # The host saw that opening stops the recording running in the meeting.
    stop_recording = serializers.BooleanField(default=False)

    def validate_rooms(self, rooms):
        """Reject a split too large for a meeting, or a participant in two rooms."""
        identities = [
            participant["identity"]
            for room in rooms
            for participant in room["participants"]
        ]
        if len(identities) > MAX_PARTICIPANTS:
            raise serializers.ValidationError(
                _("A split holds at most %(max)d participants.")
                % {"max": MAX_PARTICIPANTS}
            )
        if len(identities) != len(set(identities)):
            raise serializers.ValidationError(
                _("A participant can be assigned to one room only.")
            )
        return rooms
