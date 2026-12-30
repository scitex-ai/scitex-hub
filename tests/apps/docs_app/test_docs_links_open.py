"""The docs overview links only to pages that open, and keeps internal notes to itself."""

import importlib
import re
import sys

import pytest

from apps.infra.public_app.services.interface_catalog import (
    distributions_with_skills,
    documentation_is_built,
)
from apps.workspace.docs_app._sphinx import resolve_sphinx_path
from apps.workspace.docs_app.views import DOCS_PAGES

OVERVIEW = "/apps/docs/content/overview/"


@pytest.fixture
def installed_here(tmp_path):
    """A folder whose packages Python finds like installed ones."""
    sys.path.insert(0, str(tmp_path))
    importlib.invalidate_caches()
    yield tmp_path
    sys.path.remove(str(tmp_path))
    importlib.invalidate_caches()


@pytest.fixture
def packages(installed_here):
    """Two packages: one ships built pages, the other only registers them."""
    for name in ("faults_built", "faults_unbuilt"):
        (installed_here / name).mkdir()
        (installed_here / name / "__init__.py").write_text("raise RuntimeError('imported')")
    (installed_here / "faults_built" / "_sphinx_html").mkdir()
    (installed_here / "faults_built" / "_sphinx_html" / "index.html").write_text("<html>")


@pytest.mark.parametrize(
    "package,built",
    [("faults_built", True), ("faults_unbuilt", False), ("faults_absent", False)],
)
def test_documentation_counts_as_built_only_when_its_pages_are_there(
    packages, package, built
):
    # Arrange
    target = package
    # Act
    answer = documentation_is_built(target)
    # Assert
    assert answer is built


def test_a_package_is_not_imported_to_look_for_its_pages(packages):
    # Arrange
    target = "faults_built"
    # Act
    documentation_is_built(target)
    # Assert
    assert target not in sys.modules


@pytest.fixture
def skill_declarations(installed_here, settings):
    """``moved-kit``'s skills are declared by itself and by ``new-home``."""
    settings.PUBLIC_SKILL_PACKAGES = ("moved-kit", "new-home")
    for owner, namespaces in (
        ("moved-kit", ["moved-kit"]),
        ("new-home", ["new-home", "moved-kit"]),
    ):
        info = installed_here / f"{owner.replace('-', '_')}-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {owner}\nVersion: 1.0\n"
        )
        lines = "".join(f"{name} = some_module\n" for name in namespaces)
        (info / "entry_points.txt").write_text(f"[scitex_dev.skills]\n{lines}")


def test_skills_with_two_owners_open_only_under_the_unambiguous_one(
    skill_declarations,
):
    # Arrange
    names = {"moved-kit", "new-home"}
    # Act
    linked = distributions_with_skills() & names
    # Assert
    assert linked == {"new-home"}


@pytest.mark.django_db
def test_every_documentation_link_of_the_overview_opens(client):
    # Arrange
    html = client.get(OVERVIEW).content.decode()
    links = set(
        re.findall(r'href="(/(?:apps/docs/sphinx|docs/skills|docs/api)/[^"]+)"', html)
    )
    # Act
    dead = [link for link in links if client.get(link).status_code != 200]
    # Assert
    assert (dead, bool(links)) == ([], True)


def test_every_package_in_the_sidebar_has_pages():
    # Arrange
    names = [page["label"] for page in DOCS_PAGES if page["slug"].startswith("pkg-")]
    # Act
    empty = [name for name in names if resolve_sphinx_path(name) is None]
    # Assert
    assert empty == []


@pytest.mark.django_db
@pytest.mark.parametrize("page", ["overview", "api-scholar", "api-mcp"])
@pytest.mark.parametrize(
    "note", ["unverified", "not been inspected", "not inspected", "certify"]
)
def test_the_docs_show_no_note_meant_for_developers(client, page, note):
    # Arrange
    url = f"/apps/docs/content/{page}/"
    # Act
    html = client.get(url).content.decode()
    # Assert
    assert note not in html
