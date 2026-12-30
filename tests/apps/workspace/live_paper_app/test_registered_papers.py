"""A paper that an app handed over opens for the project's readers, never in public."""

from pathlib import Path

import pytest
from scitex_live_paper import register_bundle

from apps.workspace.live_paper_app.mount import (
    bundle_directory,
    hub_resolver,
    readable_bundle,
)

from tests.apps.workspace.live_paper_app.test_built_bundle import (  # noqa: F401
    _compile,
    _request,
    project,
)


def _registered(root, name, app="writer"):
    """A paper an app built in a folder of its own and registered."""
    folder = root / f".scitex/{app}/articles/{name}"
    folder.mkdir(parents=True)
    (folder / "claims.json").write_text("[]")
    (folder / "manuscript.tex").write_text(f"\\documentclass{{article}} % {name}")
    register_bundle(root, folder, app=app)
    return folder


def _opened(request=None):
    """The text of the manuscript the page would show."""
    bundle = hub_resolver(request or _request()).source.load()
    return Path(bundle.manuscript_path).read_text()


def test_a_registered_paper_opens_without_a_compiled_manuscript(project):  # noqa: F811
    # Arrange
    _registered(project, "one")
    # Act
    text = _opened()
    # Assert
    assert text.endswith("% one")


def test_of_several_registered_papers_the_newest_opens(project):  # noqa: F811
    # Arrange
    _registered(project, "one")
    _registered(project, "two")
    # Act
    text = _opened()
    # Assert
    assert text.endswith("% two")


def test_a_registered_paper_comes_before_the_compiled_one(project):  # noqa: F811
    # Arrange: the order of the package's own API and CLI
    _compile(project)
    _registered(project, "one")
    # Act
    text = _opened()
    # Assert
    assert text.endswith("% one")


@pytest.mark.parametrize("name", ["draft", "published"])
def test_a_public_page_does_not_find_a_registered_paper(project, name):  # noqa: F811
    # Arrange
    _registered(project, name)
    # Act
    directory = bundle_directory(project)
    # Assert
    assert directory == project


@pytest.fixture
def reader(db):
    from django.contrib.auth.models import User

    return User.objects.create_user("lp-reader")


@pytest.fixture
def writer_restricted(db):
    """Writer is open only to whom its audience names: here to nobody."""
    from apps.workspace.apps_app.models import AppAudience

    return AppAudience.objects.create(app_name="writer")


def test_who_may_not_open_the_app_gets_the_placed_paper(
    project,  # noqa: F811
    reader,
    writer_restricted,
):
    # Arrange
    _registered(project, "result")
    _compile(project)
    # Act
    readable = readable_bundle(project, reader)
    # Assert
    assert readable is None


def test_who_is_in_the_apps_audience_gets_its_paper(
    project,  # noqa: F811
    reader,
    writer_restricted,
):
    # Arrange
    folder = _registered(project, "result")
    writer_restricted.users.add(reader)
    # Act
    readable = readable_bundle(project, reader)
    # Assert
    assert readable == folder


def test_a_paper_of_an_unknown_app_is_not_shown(project, reader):  # noqa: F811
    # Arrange
    _registered(project, "result", app="nobody-knows")
    # Act
    readable = readable_bundle(project, reader)
    # Assert
    assert readable is None


@pytest.mark.parametrize("invited", [True, False])
def test_who_may_look_at_the_app_gets_its_paper(
    project,  # noqa: F811
    reader,
    writer_restricted,
    settings,
    rf,
    invited,
):
    # Arrange
    from apps.infra.project_app.models import Project, ProjectMembership
    from apps.infra.workspace_app.registry import get_module

    settings.LOOK_ONLY_APPS = ("writer",)
    folder = _registered(project, "result")
    owner = type(reader).objects.create_user("lp-owner")
    writer_restricted.users.add(owner)
    row = Project.objects.create(
        name="looked", slug="looked", owner=owner, visibility="private"
    )
    if invited:
        ProjectMembership.objects.create(
            project=row, user=reader, permission_level="read", role="viewer"
        )
    request = rf.get("/apps/live-paper/", {"project": "lp-owner/looked"})
    request.user = reader
    writer = get_module("writer")
    before, writer.look_only = writer.look_only, True
    # Act
    try:
        readable = readable_bundle(project, reader, request)
    finally:
        writer.look_only = before
    # Assert
    assert readable == (folder if invited else None)
