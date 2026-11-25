"""Tests for the admin application domain class."""

from django.conf import settings
from django.urls import reverse

import pytest

from core import models

pytestmark = pytest.mark.django_db


def test_application_without_domain(client, settings):
    """
    Newly created applications should enforce at least one domain.
    """
    settings.APPLICATION_DOMAIN_REQUIRED = True
    response = client.post(
        reverse("admin:core_application_add"),
        {
            "name": "My app",
            "client_id": "test-client-id",
            "is_active": "on",
            "allowed_domains-TOTAL_FORMS": "0",
            "allowed_domains-INITIAL_FORMS": "0",
            "allowed_domains-MIN_NUM_FORMS": "0",
            "allowed_domains-MAX_NUM_FORMS": "1000",
        },
    )

    validation = response.context["inline_admin_formsets"][0].formset.non_form_errors()[
        0
    ]
    assert not models.Application.objects.exists()
    assert validation == "At least one email domain is required for an application."


def test_application_with_domains(client, settings):
    """
    Newly created applications should enforce at least one domain.
    """
    settings.APPLICATION_DOMAIN_REQUIRED = True
    response = client.post(
        reverse("admin:core_application_add"),
        {
            "name": "My app",
            "client_id": "test-client-id",
            "is_active": "on",
            "allowed_domains-TOTAL_FORMS": "1",
            "allowed_domains-INITIAL_FORMS": "0",
            "allowed_domains-MIN_NUM_FORMS": "0",
            "allowed_domains-MAX_NUM_FORMS": "1000",
            "allowed_domains-0-domain": "example.com",
        },
    )

    assert response.status_code == 302
    assert models.Application.objects.exists()


def test_application_by_deleting_existing_domain(client, settings):
    """
    Previous applications upon update should enforce atleast one domain.
    """
    settings.APPLICATION_DOMAIN_REQUIRED = True
    response = client.post(
        reverse("admin:core_application_add"),
        {
            "name": "My app",
            "client_id": "test-client-id",
            "is_active": "on",
            "allowed_domains-TOTAL_FORMS": "1",
            "allowed_domains-INITIAL_FORMS": "0",
            "allowed_domains-MIN_NUM_FORMS": "0",
            "allowed_domains-MAX_NUM_FORMS": "1000",
            "allowed_domains-0-domain": "example.com",
        },
    )
    assert response.status_code == 302
    assert models.Application.objects.exists()
    application = models.Application.objects.get(client_id="test-client-id")
    domain = application.allowed_domains.get()
    response_del = client.post(
        reverse("admin:core_application_change", args=[application.pk]),
        {
            "name": "My app",
            "is_active": "on",
            "allowed_domains-TOTAL_FORMS": "1",
            "allowed_domains-INITIAL_FORMS": "1",
            "allowed_domains-MIN_NUM_FORMS": "0",
            "allowed_domains-MAX_NUM_FORMS": "1000",
            "allowed_domains-0-id": str(domain.pk),
            "allowed_domains-0-application": str(application.pk),
            "allowed_domains-0-domain": "example.com",
            "allowed_domains-0-DELETE": "on",
        },
    )
    validation = response_del.context["inline_admin_formsets"][
        0
    ].formset.non_form_errors()[0]
    assert validation == "At least one email domain is required for an application."


def test_application_without_domain_required(client, settings):
    """
        Should allow empty domains upon application creation.
    """
    settings.APPLICATION_DOMAIN_REQUIRED = False
    response_awd = client.post(
        reverse("admin:core_application_add"),
        {
            "name": "My app",
            "client_id": "test-client-id",
            "is_active": "on",
            "allowed_domains-TOTAL_FORMS": "0",
            "allowed_domains-INITIAL_FORMS": "0",
            "allowed_domains-MIN_NUM_FORMS": "0",
            "allowed_domains-MAX_NUM_FORMS": "1000",
        },
    )
    assert response_awd.status_code == 302
    assert models.Application.objects.exists()
