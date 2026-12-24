"""A paper that an app handed over opens for the project's readers, never in public."""

from pathlib import Path

import pytest
from scitex_live_paper import register_bundle

from apps.workspace.live_paper_app.mount import bundle_directory, hub_resolver

from tests.apps.workspace.live_paper_app.test_built_bundle import (  # noqa: F401
    _compile,
    _request,
    project,
)


def _registered(root, name):
    """A paper an app built in a folder of its own and registered."""
    folder = root / f".scitex/seri/articles/{name}"
    folder.mkdir(parents=True)
    (folder / "claims.json").write_text("[]")
    (folder / "manuscript.tex").write_text(f"\\documentclass{{article}} % {name}")
    register_bundle(root, folder, app="seri")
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
