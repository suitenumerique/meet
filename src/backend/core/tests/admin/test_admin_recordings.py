"""Tests for the recording admin."""

from django.urls import reverse

import pytest

from core import factories

pytestmark = pytest.mark.django_db


def test_recording_changelist_filter_by_livekit_cluster(_client):
    """Recordings are listed and filtered by their LiveKit cluster."""
    recording = factories.RecordingFactory(livekit_cluster="paris")
    factories.RecordingFactory(livekit_cluster="lyon")

    response = _client.get(
        reverse("admin:core_recording_changelist"), {"livekit_cluster": "paris"}
    )

    assert response.status_code == 200
    changelist = response.context["cl"]
    assert "livekit_cluster" in changelist.list_display
    cluster_filter = next(
        spec for spec in changelist.filter_specs if spec.field_path == "livekit_cluster"
    )
    assert list(cluster_filter.lookup_choices) == ["lyon", "paris"]
    assert list(changelist.result_list) == [recording]
