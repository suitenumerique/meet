"""Scenarios of joins, lost LiveKit webhooks and reconciliations."""

import json
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.utils import timezone

import pytest
from freezegun import freeze_time
from rest_framework.test import APIClient

from core.factories import RoomFactory
from core.livekit.clusters import get_livekit_clusters
from core.livekit.reconciliation import absence_grace
from core.models import Placement, RoomAccessLevel
from core.services.lobby import LobbyService
from core.services.sip_management import SIPManagement
from core.tests.utils import livekit_cluster_entry, random_remote_addr

pytestmark = [pytest.mark.django_db, pytest.mark.real_livekit_room_creation]


@pytest.fixture(name="livekit")
def livekit_fixture(fake_livekit_clusters, settings):
    """Register the Paris and Lyon clusters, placing new rooms on Lyon."""
    settings.LIVEKIT_CLUSTERS = json.dumps(
        [livekit_cluster_entry("paris"), livekit_cluster_entry("lyon")]
    )
    settings.ROOM_TELEPHONY_ENABLED = False
    settings.ROOMKIT_ENABLED = False
    with mock.patch("core.livekit.strategies.SystemRandom.random", return_value=0.75):
        yield fake_livekit_clusters


@pytest.fixture(name="lobby_clearings")
def lobby_clearings_fixture():
    """Mock clearing the lobby of a room, part of its cleanup."""
    with mock.patch.object(LobbyService, "clear_room_cache") as clear_room_cache:
        yield clear_room_cache


def join(room, **data):
    """Join a room anonymously and return the cluster name and SID it gets."""
    response = APIClient(REMOTE_ADDR=random_remote_addr()).post(
        f"/api/v1.0/rooms/{room.id!s}/join/", data, format="json"
    )
    assert response.status_code == 200
    credentials = response.json()["livekit"]
    [cluster] = [
        cluster
        for cluster in get_livekit_clusters()
        if cluster.url == credentials["url"]
    ]
    return cluster.name, credentials["room_sid"]


def reconcile():
    """Run the reconciliation as its job does, and return its summary line."""
    out = StringIO()
    call_command("reconcile_livekit_placements", stdout=out)
    return out.getvalue()


def placed(room):
    """Return a room's placement as (cluster, sid, absent_since), or None."""
    return (
        Placement.objects.filter(room_name=str(room.id))
        .values_list("cluster", "sid", "absent_since")
        .first()
    )


def test_lost_room_finished_cleaned_up(livekit, lobby_clearings):
    """
    After a lost room_finished, reconciliations mark the placement absent, then
    delete it after absence_grace() and clean up the room, lobby included. A
    participant reporting the LiveKit room missing then has it placed and
    created again.
    """
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    name = str(room.id)
    cluster_name, sid = join(room)
    assert cluster_name == "lyon"
    assert placed(room) == ("lyon", sid, None)
    assert join(room, ensure_room=False) == ("lyon", sid)

    livekit.finish("lyon", name)

    with freeze_time(timezone.now() + timedelta(minutes=1)) as clock:
        assert "1 marked absent," in reconcile()
        marked_at = timezone.now()
        assert placed(room) == ("lyon", sid, marked_at)
        lobby_clearings.assert_not_called()

        clock.tick(timedelta(seconds=absence_grace() - 1))
        assert "0 marked absent, 0 live again, 0 deleted," in reconcile()
        assert placed(room) == ("lyon", sid, marked_at)

        clock.tick(timedelta(seconds=1))
        assert "1 deleted," in reconcile()

    assert placed(room) is None
    lobby_clearings.assert_called_once_with(room.id)

    rejoined = join(room, ensure_room=False, failure="missing", failed_room_sid=sid)

    assert rejoined[0] == "lyon"
    assert rejoined[1] != sid
    assert placed(room) == ("lyon", rejoined[1], None)
    assert list(livekit.rooms["lyon"]) == [name]


def test_lost_room_started_adopted(fake_livekit_clusters, settings):
    """
    A LiveKit room whose room_started was lost is adopted by a reconciliation,
    which records the room's start and ensures its SIP dispatch rule. Joins
    then get its SID, and the next reconciliation records no new start.
    """
    settings.ROOM_TELEPHONY_ENABLED = True
    livekit = fake_livekit_clusters
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    livekit.live("default", str(room.id), "RM_started", num_participants=1)

    with mock.patch.object(SIPManagement, "ensure_dispatch_rule") as ensure:
        assert "0 repaired, 1 adopted" in reconcile()

    assert placed(room) == ("default", "RM_started", None)
    room.refresh_from_db()
    assert room.last_started_at is not None
    ensure.assert_called_once_with(room)

    with mock.patch.object(SIPManagement, "ensure_dispatch_rule") as ensure:
        assert join(room, ensure_room=False) == ("default", "RM_started")
        assert "0 repaired, 0 adopted" in reconcile()

    ensure.assert_not_called()
    assert not livekit.deleted


def test_split_room_closed_and_followed(livekit, lobby_clearings):
    """
    A room placed on one cluster also has a LiveKit room on another, its
    room_started lost. A reconciliation closes that LiveKit room, and its
    participants, reporting it deleted, are sent to the placed one. The room is
    not cleaned up.
    """
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    name = str(room.id)
    _cluster_name, sid = join(room)
    livekit.live("paris", name, "RM_split", num_participants=2)

    assert "1 closed," in reconcile()

    assert livekit.deleted == [("paris", name)]
    assert placed(room) == ("lyon", sid, None)

    assert join(
        room, ensure_room=False, failure="deleted", failed_room_sid="RM_split"
    ) == ("lyon", sid)

    assert (
        "0 marked absent, 0 live again, 0 deleted, 0 repaired, 0 adopted, 0 closed"
        in (reconcile())
    )
    assert placed(room) == ("lyon", sid, None)
    lobby_clearings.assert_not_called()


def test_failed_over_room_late_creation_closed(livekit):
    """
    A room whose cluster times out creating its LiveKit room is placed on
    another. A reconciliation closes the LiveKit room the first cluster
    created late anyway.
    """
    room = RoomFactory(access_level=RoomAccessLevel.PUBLIC)
    name = str(room.id)
    livekit.errors["lyon", "create_room"] = TimeoutError()

    cluster_name, sid = join(room)

    assert cluster_name == "paris"
    assert placed(room) == ("paris", sid, None)
    assert not livekit.rooms["lyon"]

    livekit.live("lyon", name, "RM_late")

    assert "1 closed" in reconcile()

    assert livekit.deleted == [("lyon", name)]
    assert join(room, ensure_room=False) == ("paris", sid)
