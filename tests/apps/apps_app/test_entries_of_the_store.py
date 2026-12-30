"""An app's entry in the store belongs to its author and its project."""

import json

import pytest
from rest_framework.test import APIClient

from apps.infra.gitea_app.webhook_auth import SIGNATURE_HEADER, sign_gitea_body
from apps.infra.project_app.models import Project
from apps.workspace.apps_app.models import (
    AppsModule,
    DevInstallation,
    ModuleSubmission,
)
from apps.workspace.apps_app.services.entries import NotAvailable, entry_for

pytestmark = pytest.mark.django_db

KEY = "test-webhook-key-not-real"


def _project(owner, slug, **more):
    Project.objects.bulk_create([Project(name=slug, slug=slug, owner=owner, **more)])
    return Project.objects.get(owner=owner, slug=slug)


@pytest.fixture
def ann(django_user_model):
    return django_user_model.objects.create_user("ann", email="ann@example.org")


@pytest.fixture
def ben(django_user_model):
    return django_user_model.objects.create_user("ben", email="ben@example.org")


@pytest.fixture
def entry(ann):
    return AppsModule.objects.create(
        module_name="tide_app",
        author=ann,
        project=_project(ann, "tide"),
        visibility="public",
    )


def _answer(project, name):
    try:
        found = entry_for(project, name)
    except NotAvailable:
        return "not available"
    return "new" if found.pk is None else found.pk


# --- the rule ----------------------------------------------------------------


@pytest.mark.parametrize("name", ["tide_app", "Tide", "tide-app", "TIDE_APP"])
def test_a_name_in_use(entry, ben, name):
    # Arrange
    project = _project(ben, "waves")
    # Act
    found = _answer(project, name)
    # Assert
    assert found == "not available"


def test_the_place_of_another_project(entry, ben):
    # Arrange
    project = _project(ben, "tide")
    # Act
    found = _answer(project, "something_else_app")
    # Assert
    assert found == "not available"


def test_the_same_author_with_another_project(entry, ann):
    # Arrange
    project = _project(ann, "waves")
    # Act
    found = _answer(project, "tide_app")
    # Assert
    assert found == "not available"


def test_the_own_app_again(entry):
    # Arrange
    project = entry.project
    # Act
    found = _answer(project, "tide_app")
    # Assert
    assert found == entry.pk


def test_the_own_app_after_its_project_was_made_anew(entry, ann):
    # Arrange
    AppsModule.objects.filter(pk=entry.pk).update(project=None)
    project = _project(ann, "tide-two")
    # Act
    found = _answer(project, "tide_app")
    # Assert
    assert found == entry.pk


@pytest.mark.parametrize(
    "name", ["writer", "Live-Paper", "live_paper_app", "console", ""]
)
def test_the_names_of_the_hubs_own_apps(ben, name):
    # Arrange
    AppsModule.objects.all().delete()  # also before their entries are made
    project = _project(ben, "waves")
    # Act
    found = _answer(project, name)
    # Assert
    assert found == "not available"


def test_an_entry_of_the_hub_itself(ann):
    # Arrange
    project = _project(ann, "moon")
    AppsModule.objects.create(
        module_name="moon_app", author=ann, project=project, is_builtin=True
    )
    # Act
    found = _answer(project, "moon_app")
    # Assert
    assert found == "not available"


def test_a_free_name(ben):
    # Arrange
    project = _project(ben, "waves")
    # Act
    found = _answer(project, "waves_app")
    # Assert
    assert found == "new"


# --- each way of submitting ----------------------------------------------------


def _state(entry):
    entry.refresh_from_db()
    return entry.author.username, entry.project.owner.username, entry.visibility


def test_from_the_command_line(entry, ben):
    # Arrange
    _project(ben, "waves")
    client = APIClient()
    client.force_authenticate(ben)
    body = {"project_name": "waves", "manifest": {"name": "tide_app"}}
    # Act
    answer = client.post("/api/apps/submit/", body, format="json")
    # Assert
    assert (answer.status_code, _state(entry)) == (409, ("ann", "ann", "public"))


def test_from_the_page_of_a_project(entry, ben, client):
    # Arrange
    _project(ben, "tide")
    client.force_login(ben)
    # Act
    answer = client.post(
        "/ben/tide/api/app/submit/", data="{}", content_type="application/json"
    )
    # Assert
    assert (answer.status_code, _state(entry)) == (409, ("ann", "ann", "public"))


@pytest.fixture
def installed(entry, ben, settings, tmp_path):
    """Ben tries Ann's public app privately."""
    settings.BASE_DIR = tmp_path
    Project.objects.filter(pk=entry.project_id).update(visibility="public")
    folder = tmp_path / "data/users/ann/proj/tide"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"name": "tide_app"}))
    return DevInstallation.objects.create(
        user=ben, source_owner="ann", source_repo="tide", module_name="dev__ann__tide"
    )


def test_from_an_app_somebody_only_tries(entry, installed, ben, client):
    # Arrange
    client.force_login(ben)
    # Act
    answer = client.post("/apps/store/api/dev/ann/tide/submit/")
    # Assert
    assert (answer.status_code, _state(entry)) == (
        403,
        ("ann", "ann", "public"),
    )


def test_the_answer_names_nobody(entry, ben):
    # Arrange
    _project(ben, "waves")
    client = APIClient()
    client.force_authenticate(ben)
    body = {"project_name": "waves", "manifest": {"name": "tide_app"}}
    # Act
    answer = client.post("/api/apps/submit/", body, format="json")
    # Assert
    assert answer.json()["error"] == (
        "This name is not available for an app. Choose another name."
    )


# --- an approval -----------------------------------------------------------------


@pytest.mark.parametrize("number, status", [(7, "approved"), (8, "pending")])
def test_an_approval_is_for_the_request_it_was_given_for(
    ann, client, settings, number, status
):
    # Arrange
    settings.SCITEX_HUB_GITEA_WEBHOOK_SECRET = KEY
    entry = AppsModule.objects.create(
        module_name="waves_app", author=ann, project=_project(ann, "waves")
    )
    submission = ModuleSubmission.objects.create(
        module=entry, submitted_by=ann, pr_url="/scitex-apps/waves/pull/7/"
    )
    body = json.dumps(
        {
            "action": "closed",
            "pull_request": {"merged": True, "number": number},
            "repository": {"name": "waves"},
        }
    ).encode()
    client.raise_request_exception = False
    # Act
    client.post(
        "/api/apps/webhook/",
        data=body,
        content_type="application/json",
        headers={SIGNATURE_HEADER: sign_gitea_body(body, KEY)},
    )
    submission.refresh_from_db()
    # Assert
    assert submission.status == status
