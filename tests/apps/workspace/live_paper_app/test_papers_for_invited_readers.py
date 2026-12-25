"""An app opens its paper by folder and project: whoever was invited sees it.

Found on dev by looking (2026-12-24): a reader of a SERI project got "paper is outside
your workspace" where the article should be, and a guest the page for guests.
"""

import os
import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.utils import timezone
from scitex_live_paper import BundleAccessDenied, register_bundle

from apps.infra.accounts_app.models import UserProfile
from apps.infra.llm_app.assistant.app_operations import _may_ask_for_steps
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services.guest_access import guest_request_decision
from apps.infra.workspace_app.registry import (
    ModuleConfig,
    register_module,
    unregister_module,
)
from apps.workspace.apps_app.models import AppAudience
from apps.workspace.live_paper_app.mount import hub_resolver

pytestmark = pytest.mark.django_db

APP = "acme-survey"
PAGE = "/apps/live-paper/"
# Tests in parallel processes write into one data folder, each user into the own one.
OWNER = f"owner-{os.getpid()}"


@pytest.fixture
def world(settings):
    """A project with an article of an app its owner may use, and who may knock."""
    settings.LOOK_ONLY_APPS = (APP,)
    register_module(
        ModuleConfig(
            name=APP,
            label="Acme Survey",
            app_name="acme_survey",
            icon_fa="fas fa-poll",
            builtin=False,
            visibility="restricted",
            pip_package="acme-survey-app",
            look_only=True,
        )
    )
    names = ("owner", "viewer", "editor", "guest", "former", "stranger")
    people = {
        name: User.objects.create_user(OWNER if name == "owner" else name)
        for name in names
    }
    UserProfile.objects.filter(user=people["guest"]).update(
        account_type=UserProfile.ACCOUNT_GUEST
    )
    people["guest"] = User.objects.get(username="guest")
    AppAudience.objects.create(app_name=APP).users.add(people["owner"])
    project = Project.objects.create(
        name="papers", slug="papers", owner=people["owner"], visibility="private"
    )
    past = timezone.now() - timedelta(minutes=1)
    for name, level, until in (
        ("viewer", "read", None),
        ("editor", "write", None),
        ("guest", "read", None),
        ("former", "read", past),
    ):
        ProjectMembership.objects.create(
            project=project,
            user=people[name],
            permission_level=level,
            role="viewer",
            expires_at=until,
        )
    root = Path(project.get_local_path())
    folder = root / ".scitex" / APP / "articles" / "one"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "claims.json").write_text("[]")
    (folder / "manuscript.tex").write_text("the article")
    register_bundle(root, folder, app=APP)
    other = root / ".scitex" / "unnamed" / "two"
    other.mkdir(parents=True, exist_ok=True)
    (other / "claims.json").write_text("[]")
    yield {**people, "project": project, "article": folder, "other": other}
    shutil.rmtree(root, ignore_errors=True)
    unregister_module(APP)


def _ask(who, folder, project=f"{OWNER}/papers", method="GET", path=PAGE):
    query = {"working_dir": str(folder), "project": project}
    request = RequestFactory().generic(
        method, path, QUERY_STRING="&".join(f"{k}={v}" for k, v in query.items() if v)
    )
    request.user = who
    return request


@pytest.mark.parametrize("name", ["owner", "viewer", "guest"])
def test_whoever_may_look_at_the_app_gets_its_article(world, name):
    # Arrange
    request = _ask(world[name], world["article"])
    # Act
    bundle = hub_resolver(request).source.load()
    # Assert
    assert Path(bundle.manuscript_path).read_text() == "the article"


@pytest.mark.parametrize("name", ["former", "stranger"])
def test_whoever_is_not_invited_gets_nothing(world, name):
    # Arrange
    request = _ask(world[name], world["article"])
    # Act
    # Assert
    with pytest.raises(BundleAccessDenied):
        hub_resolver(request)


def test_an_article_of_a_closed_app_stays_closed(world, settings):
    # Arrange: reading rights in the project are no right to the app's results.
    settings.LOOK_ONLY_APPS = ()
    request = _ask(world["viewer"], world["article"])
    # Act
    # Assert
    with pytest.raises(BundleAccessDenied):
        hub_resolver(request)


def test_a_folder_outside_the_named_project_stays_closed(world, tmp_path):
    # Arrange
    (tmp_path / "claims.json").write_text("[]")
    request = _ask(world["viewer"], tmp_path)
    # Act
    # Assert
    with pytest.raises(BundleAccessDenied):
        hub_resolver(request)


def test_a_folder_without_a_project_is_still_judged_by_its_owner(world):
    # Arrange
    request = _ask(world["viewer"], world["article"], project="")
    # Act
    # Assert
    with pytest.raises(BundleAccessDenied):
        hub_resolver(request)


@pytest.mark.parametrize("path", [PAGE, f"{PAGE}api/claims"])
def test_the_gate_lets_a_guest_to_the_article(world, path):
    # Arrange
    request = _ask(world["guest"], world["article"], path=path)
    # Act
    decision = guest_request_decision(request)
    # Assert
    assert decision.allowed


@pytest.mark.parametrize(
    "change",
    [
        {"method": "POST"},
        {"project": ""},
        {"project": "owner/another"},
        {"folder": "other"},
        {"folder": ""},
    ],
    ids=["writing", "no project", "another project", "no app's paper", "no paper"],
)
def test_the_gate_lets_a_guest_to_nothing_else_in_live_paper(world, change):
    # Arrange
    folder = change.pop("folder", "article")
    request = _ask(world["guest"], world.get(folder, ""), **change)
    # Act
    decision = guest_request_decision(request)
    # Assert
    assert not decision.allowed


@pytest.mark.parametrize("method, allowed", [("GET", True), ("POST", False)])
def test_a_guest_reads_the_project_menu(world, method, allowed):
    # Arrange
    request = RequestFactory().generic(method, "/api/project/scope/?app=seri")
    request.user = world["guest"]
    # Act
    decision = guest_request_decision(request)
    # Assert
    assert decision.allowed is allowed


@pytest.mark.parametrize(
    "name, offered", [("owner", True), ("editor", True), ("viewer", False)]
)
def test_steps_are_suggested_to_who_may_run_them(world, name, offered):
    # Arrange
    user = world[name]
    # Act
    may = _may_ask_for_steps(user, f"{OWNER}/papers")
    # Assert
    assert may is offered
