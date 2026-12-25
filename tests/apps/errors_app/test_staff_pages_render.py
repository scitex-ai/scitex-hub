"""What the staff pages show: affected users only with request context,
the hub's button classes, and phone-friendly list cells."""

from __future__ import annotations

import pytest
from django.urls import reverse
from django.utils import timezone

from tests.mfa_session import force_login_with_mfa

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client(client, django_user_model):
    user = django_user_model.objects.create_user(
        username="render-admin", email="render-admin@example.com", password=None
    )
    user.is_staff = user.is_superuser = True
    user.save()
    force_login_with_mfa(client, user)
    return client


def _group(fingerprint: str, title: str, request_path: str = ""):
    from apps.infra.errors_app.models import ErrorEvent, ErrorGroup

    now = timezone.now()
    group = ErrorGroup.objects.create(
        fingerprint=fingerprint * 64,
        title=title,
        first_seen=now,
        last_seen=now,
        count=2,
    )
    ErrorEvent.objects.create(group=group, timestamp=now, request_path=request_path)
    return group


def _affected_users(html: str) -> str:
    cell = html.split("<dt>Affected users</dt><dd>", 1)[1].split("</dd>", 1)[0]
    return cell.rsplit(">", 2)[-2].split("<")[0] if "<" in cell else cell


def test_no_request_context_shows_a_dash_for_affected_users(admin_client):
    # Arrange
    group = _group("a", "management command failure")
    # Act
    html = admin_client.get(
        reverse("errors_app:detail", args=[group.pk])
    ).content.decode()
    # Assert
    assert _affected_users(html) == "—"


def test_request_context_shows_the_affected_user_count(admin_client):
    # Arrange
    group = _group("b", "view failure", request_path="/writer/")
    # Act
    html = admin_client.get(
        reverse("errors_app:detail", args=[group.pk])
    ).content.decode()
    # Assert
    assert _affected_users(html) == "0"


def test_state_buttons_use_the_hub_button_classes(admin_client):
    # Arrange
    group = _group("c", "button check")
    # Act
    html = admin_client.get(
        reverse("errors_app:detail", args=[group.pk])
    ).content.decode()
    # Assert
    assert (
        'class="btn btn-primary btn-sm">Resolve' in html,
        'class="btn btn-outline-secondary btn-sm">Ignore' in html,
    ) == (True, True)


def test_list_cells_carry_labels_for_the_phone_card_layout(admin_client):
    # Arrange
    _group("d", "label check")
    # Act
    html = admin_client.get(reverse("errors_app:list")).content.decode()
    # Assert
    assert all(
        f'data-label="{label}"' in html for label in ("Count", "Users", "Last", "First")
    )
