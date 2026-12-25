"""The error pages are staff-only: everyone else gets 404, never the content."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import AnonymousUser, Permission
from django.http import Http404
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from tests.mfa_session import force_login_with_mfa

pytestmark = pytest.mark.django_db


@pytest.fixture
def group():
    from apps.infra.errors_app.models import ErrorGroup

    now = timezone.now()
    return ErrorGroup.objects.create(
        fingerprint="f" * 64,
        title="ValueError: staff-only detail",
        first_seen=now,
        last_seen=now,
        count=3,
    )


def _user(django_user_model, name, *, staff=False, superuser=False, perms=()):
    user = django_user_model.objects.create_user(
        username=name, email=f"{name}@example.com", password=None
    )
    user.is_staff = staff
    user.is_superuser = superuser
    user.save()
    for codename in perms:
        user.user_permissions.add(Permission.objects.get(codename=codename))
    return django_user_model.objects.get(pk=user.pk)  # fresh permission cache


def _call(view, user, *args, method="get"):
    request = getattr(RequestFactory(), method)("/staff/errors/")
    request.user = user
    return view(request, *args)


@pytest.mark.parametrize(
    "who", ["anonymous", "ordinary user", "staff without permission"]
)
def test_the_list_is_hidden_from_everyone_but_permitted_staff(django_user_model, who):
    # Arrange
    from apps.infra.errors_app.views import error_list

    user = {
        "anonymous": lambda: AnonymousUser(),
        "ordinary user": lambda: _user(django_user_model, "plain"),
        "staff without permission": lambda: _user(django_user_model, "s0", staff=True),
    }[who]()
    # Act
    # Assert
    with pytest.raises(Http404):
        _call(error_list, user)


def test_a_superuser_who_is_not_staff_is_refused(django_user_model):
    # Arrange
    from apps.infra.errors_app.views import error_list

    user = _user(django_user_model, "su", superuser=True)
    # Act
    # Assert
    with pytest.raises(Http404):
        _call(error_list, user)


def test_the_anonymous_http_request_gets_404(client, group):
    # Arrange
    url = reverse("errors_app:detail", args=[group.pk])
    # Act
    response = client.get(url)
    # Assert
    assert (response.status_code, b"staff-only detail" in response.content) == (
        404,
        False,
    )


def test_scitex_admin_like_staff_sees_the_list(client, django_user_model, group):
    # Arrange
    admin = _user(django_user_model, "scitex-admin-like", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    # Act
    response = client.get(reverse("errors_app:list"))
    # Assert
    assert (response.status_code, b"staff-only detail" in response.content) == (
        200,
        True,
    )


def test_staff_with_view_permission_sees_the_detail(client, django_user_model, group):
    # Arrange
    viewer = _user(django_user_model, "viewer", staff=True, perms=["view_errorgroup"])
    force_login_with_mfa(client, viewer)
    # Act
    response = client.get(reverse("errors_app:detail", args=[group.pk]))
    # Assert
    assert (response.status_code, b"staff-only detail" in response.content) == (
        200,
        True,
    )


def test_view_permission_alone_cannot_change_state(django_user_model, group):
    # Arrange
    from apps.infra.errors_app.views import error_action

    viewer = _user(django_user_model, "viewer2", staff=True, perms=["view_errorgroup"])
    # Act
    # Assert
    with pytest.raises(Http404):
        _call(error_action, viewer, group.pk, "resolve", method="post")


def test_actions_refuse_get(client, django_user_model, group):
    # Arrange
    admin = _user(django_user_model, "adm-get", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    # Act
    response = client.get(reverse("errors_app:action", args=[group.pk, "resolve"]))
    # Assert
    assert response.status_code == 405


def test_actions_require_a_csrf_token(django_user_model, group):
    # Arrange
    from django.test import Client

    admin = _user(django_user_model, "adm-csrf", staff=True, superuser=True)
    csrf_client = Client(enforce_csrf_checks=True)
    force_login_with_mfa(csrf_client, admin)
    # Act
    response = csrf_client.post(
        reverse("errors_app:action", args=[group.pk, "resolve"])
    )
    # Assert
    assert response.status_code == 403


def test_resolve_records_who_and_when(client, django_user_model, group):
    # Arrange
    admin = _user(django_user_model, "adm-res", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    # Act
    client.post(reverse("errors_app:action", args=[group.pk, "resolve"]))
    # Assert
    group.refresh_from_db()
    assert (group.status, group.resolved_by_id, group.resolved_at is not None) == (
        "resolved",
        admin.pk,
        True,
    )


def test_ignore_then_reopen_returns_to_open(client, django_user_model, group):
    # Arrange
    admin = _user(django_user_model, "adm-ign", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    client.post(reverse("errors_app:action", args=[group.pk, "ignore"]))
    # Act
    client.post(reverse("errors_app:action", args=[group.pk, "reopen"]))
    # Assert
    group.refresh_from_db()
    assert group.status == "open"


def test_an_unknown_action_is_404(client, django_user_model, group):
    # Arrange
    admin = _user(django_user_model, "adm-unk", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    # Act
    response = client.post(reverse("errors_app:action", args=[group.pk, "delete"]))
    # Assert
    assert response.status_code == 404


def test_the_list_sorts_by_frequency(client, django_user_model):
    # Arrange
    from apps.infra.errors_app.models import ErrorGroup

    now = timezone.now()
    for i, count in enumerate((5, 50, 1)):
        ErrorGroup.objects.create(
            fingerprint=str(i) * 64,
            title=f"group-{count}",
            first_seen=now,
            last_seen=now,
            count=count,
        )
    admin = _user(django_user_model, "adm-sort", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    # Act
    response = client.get(reverse("errors_app:list") + "?sort=frequent")
    # Assert
    titles = [g.title for g in response.context["page"]]
    assert titles == ["group-50", "group-5", "group-1"]
