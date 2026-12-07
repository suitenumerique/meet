"""Test that the update-participant endpoint leaves a participant's open app alone."""

import random
from uuid import uuid4

from django.urls import reverse

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from core.factories import RoomFactory, UserFactory, UserResourceAccessFactory

pytestmark = pytest.mark.django_db


def update_participant_as_privileged(attributes):
    """Send attributes for another participant as a room owner or administrator."""
    room = RoomFactory()
    user = UserFactory()
    UserResourceAccessFactory(
        resource=room, user=user, role=random.choice(["administrator", "owner"])
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return client.post(
        reverse("rooms-update-participant", kwargs={"pk": room.id}),
        {"participant_identity": str(uuid4()), "attributes": attributes},
        format="json",
    )


def test_api_apps_update_participant_cannot_open_an_app(livekit_client):
    """Only the participant opens or closes an app on their own stage."""
    response = update_participant_as_privileged({"app": "board"})

    assert response.status_code == status.HTTP_200_OK
    request = livekit_client.room.update_participant.call_args.args[0]
    assert "app" not in request.attributes


def test_api_apps_update_participant_lowering_a_hand_keeps_working(
    livekit_client,
):
    """The frontend lowers a hand by sending the participant's whole attributes."""
    response = update_participant_as_privileged({"app": "board", "handRaisedAt": ""})

    assert response.status_code == status.HTTP_200_OK
    request = livekit_client.room.update_participant.call_args.args[0]
    assert dict(request.attributes) == {"handRaisedAt": ""}
