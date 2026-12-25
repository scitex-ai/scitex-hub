"""HTTP coverage for the project file handoff used by mounted apps."""

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.infra.project_app.models import Project


@pytest.fixture
def project_file(settings, tmp_path):
    settings.BASE_DIR = tmp_path
    owner, viewer, outsider = User.objects.bulk_create(
        [User(username=f"handoff-{role}") for role in ("owner", "viewer", "outsider")]
    )
    [project] = Project.objects.bulk_create(
        [Project(owner=owner, slug="figures", name="Figures", visibility="public")]
    )
    project.collaborators.add(viewer)
    root = tmp_path / "data" / "users" / owner.username / "proj" / project.slug
    root.mkdir(parents=True)
    artifact = root / "figure.unrecognized"
    artifact.write_text("A project file")
    return (
        viewer,
        outsider,
        root,
        {"project": f"{owner.username}/{project.slug}", "path": artifact.name},
    )


@pytest.mark.django_db
def test_collaborator_can_resolve_a_project_file(client, project_file):
    # Arrange
    viewer, _, _, query = project_file
    client.force_login(viewer)

    # Act
    response = client.get(reverse("api-hub_artifact_openers_list"), query)

    # Assert
    assert (
        response.status_code,
        response.json()["data"],
        "no-store" in response.headers["Cache-Control"],
    ) == (200, [], True)


@pytest.mark.django_db
def test_public_project_file_handoff_requires_membership(client, project_file):
    # Arrange
    _, outsider, _, query = project_file
    client.force_login(outsider)

    # Act
    response = client.get(reverse("api-hub_artifact_openers_list"), query)

    # Assert
    assert (response.status_code, response.json()["code"]) == (
        404,
        "api.unknown_project",
    )


@pytest.mark.django_db
def test_missing_or_outside_artifact_has_the_same_response(client, project_file):
    # Arrange
    viewer, _, root, query = project_file
    external = root.parent / "external.recipe.yaml"
    external.write_text("{}")
    (root / "shortcut.recipe.yaml").symlink_to(external)
    client.force_login(viewer)
    url = reverse("api-hub_artifact_openers_list")

    # Act
    responses = [
        client.get(url, {**query, "path": path})
        for path in (
            "missing.recipe.yaml",
            "../external.recipe.yaml",
            "shortcut.recipe.yaml",
        )
    ]

    # Assert
    assert [
        (response.status_code, response.json()["code"]) for response in responses
    ] == [(404, "api.not_found")] * 3


@pytest.mark.django_db
def test_request_requires_an_explicit_project(client, project_file):
    # Arrange
    viewer, _, _, query = project_file
    client.force_login(viewer)

    # Act
    response = client.get(
        reverse("api-hub_artifact_openers_list"), {"path": query["path"]}
    )

    # Assert
    assert response.status_code == 400
