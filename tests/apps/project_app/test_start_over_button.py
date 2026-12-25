"""The Start over button and dialog are rendered only where they work, in the user's language."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.template.loader import render_to_string
from django.test import RequestFactory, override_settings
from django.utils import translation

from apps.infra.project_app.models import Project

pytestmark = pytest.mark.django_db
PROJECT_ROOT = Path(__file__).resolve().parents[3]
PANE = "global_base_partials/workspace_worktree_pane.html"


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    subprocess.run([sys.executable, str(script)], cwd=PROJECT_ROOT, check=True)
    translation.trans_real._translations.clear()


def _pane(user, project) -> str:
    request = RequestFactory().get("/")
    request.user = user
    return render_to_string(PANE, {"current_project": project, "user": user}, request)


@pytest.fixture
def project():
    owner = User.objects.create_user("sb-owner")
    return Project.objects.create(name="lab", slug="lab", owner=owner)


@pytest.mark.parametrize(("switched_on", "offered"), [(True, True), (False, False)])
def test_the_owner_is_offered_it_where_it_is_switched_on(project, switched_on, offered):
    # Arrange
    switch = override_settings(SCITEX_HUB_PROJECT_START_OVER_ENABLED=switched_on)
    # Act
    with switch:
        html = _pane(project.owner, project)
    # Assert
    assert ("data-start-over-open" in html, "start-over-dialog" in html) == (
        offered,
        offered,
    )


@pytest.mark.parametrize("who", ["visitor", "stranger"])
def test_nobody_else_is_offered_it(project, who):
    # Arrange
    user = AnonymousUser() if who == "visitor" else User.objects.create_user("sb-x")
    # Act
    with override_settings(SCITEX_HUB_PROJECT_START_OVER_ENABLED=True):
        html = _pane(user, project)
    # Assert
    assert "start-over" not in html


@pytest.mark.parametrize(
    ("language", "title", "stays"),
    [
        ("ja", "資料を残して最初からやり直す", "残るもの"),
        ("en", "Start over, keep my sources", "This stays"),
    ],
)
def test_the_dialog_speaks_the_users_language(project, language, title, stays):
    # Arrange
    switch = override_settings(SCITEX_HUB_PROJECT_START_OVER_ENABLED=True)
    # Act
    with switch, translation.override(language):
        html = _pane(project.owner, project)
    # Assert
    assert (title in html, f"<h3>{stays}</h3>" in html) == (True, True)


def test_the_home_project_is_not_offered_it(project):
    # Arrange: its folder is a link to the owner's whole home.
    project.is_home = True
    # Act
    with override_settings(SCITEX_HUB_PROJECT_START_OVER_ENABLED=True):
        html = _pane(project.owner, project)
    # Assert
    assert "start-over" not in html
