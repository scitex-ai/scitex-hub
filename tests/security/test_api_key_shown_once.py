"""A new API key is shown once, in the creating response, and stored nowhere.

The settings page used to park the plaintext key in the session between the
POST and the redirected GET, so it sat in the session store until the next
page view. Now the POST response renders it (with ``Cache-Control:
no-store``) and the session never holds it. The legacy admin page for the
old ``public_app`` key table no longer shows its raw column either.
"""

import re

import pytest
from django.contrib import admin
from django.contrib.auth.models import User
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.infra.accounts_app.models import APIKey
from apps.infra.public_app.models import APIKey as LegacyAPIKey

pytestmark = [pytest.mark.security, pytest.mark.django_db]

KEY_RE = re.compile(r"scitex_[0-9a-f]{64}")


@pytest.fixture
def created():
    """(client, response, full key) after creating one key in the UI."""
    user = User.objects.create_user(username="shown-once", password=None)
    client = Client()
    client.force_login(user)
    response = client.post(
        reverse("accounts_app:api_keys"),
        {"action": "create", "name": "laptop", "scopes": ["*:read"]},
    )
    row = APIKey.objects.get(user=user, name="laptop")
    shown = KEY_RE.findall(response.content.decode())
    full = next((k for k in shown if APIKey.hash_key(k) == row.key_hash), "")
    return client, response, full


def test_creating_response_shows_the_key(created):
    # Arrange
    _client, _response, full = created
    # Act: the fixture found a value in the body that hashes to the new row
    match = KEY_RE.fullmatch(full)
    # Assert
    assert match is not None


def test_creating_response_is_not_cacheable(created):
    # Arrange
    _client, response, _full = created
    # Act
    header = response.get("Cache-Control", "")
    # Assert
    assert "no-store" in header


def test_session_never_holds_the_key(created):
    # Arrange
    client, _response, full = created
    # Act
    stored = [str(value) for value in dict(client.session).values()]
    # Assert
    assert full not in stored


def test_next_page_view_does_not_show_the_key_again(created):
    # Arrange
    client, _response, full = created
    # Act
    body = client.get(reverse("accounts_app:api_keys")).content.decode()
    # Assert
    assert full not in body


def test_legacy_key_admin_form_omits_the_raw_column():
    # Arrange
    staff = User.objects.create_superuser(username="legacy-admin", password=None)
    request = RequestFactory().get("/admin/")
    request.user = staff
    model_admin = admin.site._registry[LegacyAPIKey]
    # Act
    fields = model_admin.get_form(request)().fields
    # Assert
    assert "key" not in fields
