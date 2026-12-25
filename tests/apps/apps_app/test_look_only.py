"""Who may look at an app's pages with an invitation that only allows reading."""

import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.http import Http404, HttpResponse
from django.test import RequestFactory
from django.utils import timezone

from apps.infra.accounts_app.models import UserProfile
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services.guest_access import guest_request_decision
from apps.infra.workspace_app.registry import (
    ModuleConfig,
    register_module,
    unregister_module,
)
from apps.workspace.apps_app.models import AppAudience
from apps.workspace.apps_app.services.app_audience import AppAudienceMiddleware
from apps.workspace.apps_app.services.look_only import may_look, results_to_look_at

pytestmark = pytest.mark.django_db

APP = "acme-survey"


def _app(look_only=True):
    return ModuleConfig(
        name=APP,
        label="Acme Survey",
        app_name="acme_survey",
        icon_fa="fas fa-poll",
        builtin=False,
        visibility="restricted",
        pip_package="acme-survey-app",
        look_only=look_only,
    )


@pytest.fixture
def world(settings):
    """An owner in the app's audience, and everybody else who may knock."""
    settings.LOOK_ONLY_APPS = (APP,)
    register_module(_app())
    people = {
        name: User.objects.create_user(name)
        for name in ("owner", "viewer", "guest", "former", "editor", "stranger")
    }
    UserProfile.objects.filter(user=people["guest"]).update(
        account_type=UserProfile.ACCOUNT_GUEST
    )
    people["guest"] = User.objects.get(username="guest")
    AppAudience.objects.create(app_name=APP).users.add(people["owner"])
    project = Project.objects.create(
        name="p", slug="p", owner=people["owner"], visibility="private"
    )
    past = timezone.now() - timedelta(minutes=1)
    for name, level, until in (
        ("viewer", "read", None),
        ("guest", "read", None),
        ("former", "read", past),
        ("editor", "write", None),
    ):
        ProjectMembership.objects.create(
            project=project,
            user=people[name],
            permission_level=level,
            role="viewer",
            expires_at=until,
        )
    results = Path(project.get_local_path()) / ".scitex" / APP
    shutil.rmtree(results, ignore_errors=True)
    yield {**people, "visitor": AnonymousUser(), "project": project}
    shutil.rmtree(results, ignore_errors=True)
    unregister_module(APP)


def _ask(who, query="project=owner/p", method="GET"):
    request = RequestFactory().generic(method, f"/apps/{APP}/results/?{query}")
    request.user = who
    return request


def _opens(request):
    """Whether the gate of restricted apps lets the request through."""
    try:
        AppAudienceMiddleware(lambda _request: HttpResponse("page"))(request)
    except Http404:
        return False
    return True


@pytest.mark.parametrize("name", ["viewer", "guest"])
def test_somebody_invited_to_read_may_look(world, name):
    # Arrange
    request = _ask(world[name])
    # Act
    project = may_look(request, APP)
    # Assert
    assert project == world["project"]


@pytest.mark.parametrize("name", ["former", "stranger", "visitor"])
def test_nobody_without_a_live_invitation_may_look(world, name):
    # Arrange
    request = _ask(world[name])
    # Act
    project = may_look(request, APP)
    # Assert
    assert project is None


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_looking_is_all_they_may_do(world, method):
    # Arrange
    request = _ask(world["viewer"], method=method)
    # Act
    project = may_look(request, APP)
    # Assert
    assert project is None


@pytest.mark.parametrize(
    "query",
    [
        "",
        "project=",
        "project=owner/other",
        "project=owner/p&project=owner/other",
        "project=owner/p&project_id=7",
        "project=owner/p&scope=user",
    ],
)
def test_the_address_names_exactly_one_project(world, query):
    # Arrange
    Project.objects.create(
        name="other", slug="other", owner=world["owner"], visibility="private"
    )
    # Act
    project = may_look(_ask(world["viewer"], query), APP)
    # Assert
    assert project is None


def test_a_public_project_is_no_invitation(world):
    # Arrange
    Project.objects.filter(pk=world["project"].pk).update(visibility="public")
    # Act
    project = may_look(_ask(world["stranger"]), APP)
    # Assert
    assert project is None


def test_an_app_that_does_not_declare_it_stays_closed(world):
    # Arrange
    unregister_module(APP)
    register_module(_app(look_only=False))
    # Act
    project = may_look(_ask(world["viewer"]), APP)
    # Assert
    assert project is None


def test_an_app_this_deployment_does_not_name_stays_closed(world, settings):
    # Arrange
    settings.LOOK_ONLY_APPS = ()
    # Act
    project = may_look(_ask(world["viewer"]), APP)
    # Assert
    assert project is None


def test_an_app_its_owner_may_no_longer_use_is_not_shown(world):
    # Arrange
    AppAudience.objects.get(app_name=APP).users.clear()
    # Act
    project = may_look(_ask(world["viewer"]), APP)
    # Assert
    assert project is None


@pytest.mark.parametrize(
    "name, method, opens",
    [
        ("owner", "POST", True),
        ("viewer", "GET", True),
        ("viewer", "POST", False),
        ("former", "GET", False),
        ("stranger", "GET", False),
        ("visitor", "GET", False),
    ],
)
def test_the_gate_of_restricted_apps(world, name, method, opens):
    # Arrange
    request = _ask(world[name], method=method)
    # Act
    result = _opens(request)
    # Assert
    assert result is opens


@pytest.mark.parametrize(
    "query, method, allowed",
    [
        ("project=owner/p", "GET", True),
        ("project=owner/p", "POST", False),
        ("project=owner/other", "GET", False),
        ("", "GET", False),
    ],
)
def test_the_gate_of_guest_accounts(world, query, method, allowed):
    # Arrange
    request = _ask(world["guest"], query, method)
    request.path = request.path_info = f"/apps/{APP}/results/"
    # Act
    decision = guest_request_decision(request)
    # Assert
    assert decision.allowed is allowed


@pytest.mark.parametrize(
    "name, made, offered",
    [
        ("viewer", True, [APP]),
        ("guest", True, [APP]),
        ("viewer", False, []),
        ("owner", True, []),
        ("editor", True, []),
        ("former", True, []),
        ("stranger", True, []),
        ("visitor", True, []),
    ],
)
def test_the_project_offers_its_results_to_invited_readers(world, name, made, offered):
    # Arrange
    if made:
        folder = Path(world["project"].get_local_path()) / ".scitex" / APP
        folder.mkdir(parents=True, exist_ok=True)
    # Act
    links = results_to_look_at(world[name], world["project"])
    # Assert
    assert [link["name"] for link in links] == offered


def test_the_offered_address_is_one_they_may_open(world):
    # Arrange
    folder = Path(world["project"].get_local_path()) / ".scitex" / APP
    folder.mkdir(parents=True, exist_ok=True)
    (link,) = results_to_look_at(world["viewer"], world["project"])
    request = RequestFactory().get(link["url"])
    request.user = world["viewer"]
    # Act
    project = may_look(request, APP)
    # Assert
    assert project == world["project"]
