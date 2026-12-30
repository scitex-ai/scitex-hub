"""Every workflow page and action works on real workflow records.

``views/workflows`` and ``views/actions`` hold the same views twice; both are
asked over HTTP, with a real project folder and real database records.
"""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.infra.project_app.models import Project, Workflow, WorkflowJob, WorkflowRun

pytestmark = pytest.mark.django_db

OWNER = "workflow-owner"
FIXTURES = "tests.apps.project_app.views._fixtures."
#: A definition without jobs: a run of it finishes and starts no command.
YAML = "name: Checks\njobs: {}\n"


@pytest.fixture(params=["routes_views_workflows", "routes_views_actions"])
def workflow(request, settings, tmp_path):
    """One workflow with one finished run, in a public project."""
    settings.ROOT_URLCONF = FIXTURES + request.param
    settings.BASE_DIR = tmp_path
    settings.ALLOWED_HOSTS = ["testserver"]
    owner = User.objects.create_user(OWNER, "o@example.org", "x")
    project = Project.objects.create(
        name="paper", slug="paper", owner=owner, visibility="public"
    )
    root = tmp_path / "data/users" / OWNER / "proj/paper"
    root.mkdir(parents=True, exist_ok=True)
    found = Workflow.objects.create(
        project=project,
        name="Checks",
        file_path=".scitex/workflows/checks.yml",
        yaml_content=YAML,
        trigger_events=["push"],
        created_by=owner,
    )
    run = WorkflowRun.objects.create(
        workflow=found,
        trigger_event="push",
        trigger_user=owner,
        status="completed",
        conclusion="success",
        duration_seconds=65,
        branch="main",
    )
    WorkflowJob.objects.create(run=run, name="Unit tests", job_id="unit")
    return found


@pytest.fixture
def client(workflow):
    signed_in = Client()
    signed_in.force_login(workflow.created_by)
    return signed_in


def _page(name, **which):
    return reverse(
        f"project_app:{name}", kwargs={"username": OWNER, "slug": "paper", **which}
    )


def test_the_list_shows_the_workflow(workflow, client):
    # Arrange
    address = _page("actions_list")
    # Act
    body = client.get(address).content.decode()
    # Assert
    assert _page("workflow_detail", workflow_id=workflow.id) in body


def test_the_list_counts_the_runs(workflow, client):
    # Arrange
    address = _page("actions_list")
    # Act
    stats = client.get(address).context["stats"]
    # Assert
    assert stats == {
        "total_workflows": 1,
        "enabled_workflows": 1,
        "total_runs": 1,
        "success_rate": 100.0,
    }


def test_the_workflow_page_shows_its_run(workflow, client):
    # Arrange
    address = _page("workflow_detail", workflow_id=workflow.id)
    # Act
    body = client.get(address).content.decode()
    # Assert
    assert _page("workflow_run_detail", run_id=workflow.runs.get().id) in body


def test_the_run_page_shows_its_job(workflow, client):
    # Arrange
    address = _page("workflow_run_detail", run_id=workflow.runs.get().id)
    # Act
    body = client.get(address).content.decode()
    # Assert
    assert "Unit tests" in body


def test_a_workflow_is_created_from_the_form(workflow, client):
    # Arrange
    form = {"name": "Nightly", "yaml_content": YAML}
    # Act
    client.post(_page("workflow_create"), form)
    # Assert
    assert Workflow.objects.filter(name="Nightly", yaml_content=YAML).exists()


def test_the_edit_form_shows_the_definition(workflow, client):
    # Arrange
    address = _page("workflow_edit", workflow_id=workflow.id)
    # Act
    body = client.get(address).content.decode()
    # Assert
    assert YAML.strip() in body


def test_an_edit_is_saved(workflow, client):
    # Arrange
    address = _page("workflow_edit", workflow_id=workflow.id)
    # Act
    client.post(address, {"name": "Weekly", "yaml_content": YAML})
    # Assert
    workflow.refresh_from_db()
    assert workflow.name == "Weekly"


def test_the_delete_page_names_the_workflow(workflow, client):
    # Arrange
    address = _page("workflow_delete", workflow_id=workflow.id)
    # Act
    body = client.get(address).content.decode()
    # Assert
    assert "<strong>Checks</strong>" in body


def test_a_workflow_is_deleted(workflow, client):
    # Arrange
    address = _page("workflow_delete", workflow_id=workflow.id)
    # Act
    client.post(address)
    # Assert
    assert not Workflow.objects.filter(id=workflow.id).exists()


def test_a_manual_start_records_a_run(workflow, client):
    # Arrange
    address = _page("workflow_trigger", workflow_id=workflow.id)
    # Act
    client.post(address, {"branch": "draft"})
    # Assert
    assert workflow.runs.filter(
        trigger_event="manual", trigger_user__username=OWNER, branch="draft"
    ).exists()


def test_a_workflow_is_switched_off(workflow, client):
    # Arrange
    address = _page("workflow_enable_disable", workflow_id=workflow.id)
    # Act
    client.post(address)
    # Assert
    workflow.refresh_from_db()
    assert workflow.enabled is False
