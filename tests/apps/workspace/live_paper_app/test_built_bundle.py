"""A project's Live Paper is built from its compiled Writer manuscript.

Real files, the real leaf parser and the real clew bundle writer. The
project store is switched off (``SCITEX_PROJECT_STORE=None``), the state of a
host without a Clew store: the bundle then carries the manuscript, no claims.
"""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.test import RequestFactory, override_settings
from django.utils import translation
from scitex_live_paper import BundleNotFound
from scitex_sdk.ui.project_scope import LocalProjectProvider

from apps.infra.project_app.services.writer_workspace_layout import (
    get_compiled_pdf_path,
)
from apps.workspace.live_paper_app.built_bundle import (
    AUTHOR_BUNDLE_RELPATH,
    BUILT_BUNDLE_RELPATH,
    WRITER_BUNDLE_RELPATH,
)
from apps.workspace.live_paper_app.mount import hub_resolver

PROJECT_ID = "first-study"
OWNER = "lp-owner"


def _projects_dir():
    from django.conf import settings

    return Path(settings.BASE_DIR) / f"data/users/{OWNER}/proj"


class FixtureProjectProvider(LocalProjectProvider):
    """Real file-backed provider through the host's public dotted-path SPI."""

    def __init__(self):
        from django.conf import settings

        super().__init__(
            _projects_dir(),
            state_file=Path(settings.BASE_DIR) / "project-preference.json",
        )


class FilesystemStorage:
    """The host storage SPI: a project id names a folder under the owner."""

    def project_path(self, project_id, request):
        projects = _projects_dir().resolve()
        root = (projects / project_id).resolve()
        return str(root) if root.parent == projects and root.is_dir() else None

    def can_write(self, project_id, request):
        return True


@pytest.fixture
def project(tmp_path):
    """A project root the host authorizes; no Clew store on this host."""
    root = tmp_path / f"data/users/{OWNER}/proj/{PROJECT_ID}"
    root.mkdir(parents=True)
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_APP_MODE="hub",
        SCITEX_PROJECT_PROVIDER=f"{__name__}.FixtureProjectProvider",
        SCITEX_PROJECT_STORAGE=FilesystemStorage(),
        SCITEX_PROJECT_STORE=None,
    ):
        yield root


def _compile(root, body=b"%PDF-1.4\n% compiled\n"):
    pdf = Path(get_compiled_pdf_path(root))
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(body)
    return pdf


def _request(user=None):
    request = RequestFactory().get("/apps/live-paper/", {"project": PROJECT_ID})
    request.user = user or SimpleNamespace(username=OWNER, is_authenticated=True)
    return request


@pytest.fixture
def owner(db):
    """The signed-in owner: the page's context processors read a real user."""
    from django.contrib.auth.models import User

    return User.objects.create_user(username=OWNER, password="lp-owner-pw-1")


def _viewer_html(user):
    from scitex_live_paper import mount

    patterns, _ = mount(resolver=hub_resolver)
    viewer = next(p.callback for p in patterns if p.name == "viewer_page")
    with override_settings(DEBUG=True, VITE_USE_BUILD=False):
        return viewer(_request(user)).content.decode()


def test_uncompiled_project_is_told_to_compile(project, owner):
    # Arrange
    expected = 'data-empty-title="Your paper is not compiled yet"'
    # Act
    html = _viewer_html(owner)
    # Assert
    assert expected in html


def test_a_page_without_a_paper_names_the_project_of_its_address(project):
    # Arrange: the picker must not fall back to the project used last.
    request = _request()
    # Act
    with pytest.raises(BundleNotFound):
        hub_resolver(request)
    # Assert
    selection = request.live_paper_view_selection
    assert (selection.scope, selection.id) == ("project", PROJECT_ID)


def test_the_empty_page_speaks_japanese(project):
    # Arrange
    request = _request()
    # Act
    with translation.override("ja"), pytest.raises(BundleNotFound) as missing:
        hub_resolver(request)
    # Assert
    assert (missing.value.title, missing.value.action_label) == (
        "論文はまだコンパイルされていません",
        "Writer を開く",
    )


def test_uncompiled_project_gets_one_action_into_writer(project, owner):
    # Arrange
    expected = 'data-empty-action-url="/apps/writer/?project=first-study"'
    # Act
    html = _viewer_html(owner)
    # Assert
    assert expected in html


def test_uncompiled_project_shows_no_server_path(project, owner):
    # Arrange
    server_path = str(project)
    # Act
    html = _viewer_html(owner)
    # Assert
    assert server_path not in html


def test_compiled_manuscript_becomes_the_live_paper(project):
    # Arrange
    pdf = _compile(project)
    # Act
    bundle = hub_resolver(_request()).source.load()
    # Assert
    assert bundle.manuscript_path.read_bytes() == pdf.read_bytes()


def test_built_bundle_lives_in_the_hidden_project_folder(project):
    # Arrange
    _compile(project)
    # Act
    bundle = hub_resolver(_request()).source.load()
    # Assert
    assert bundle.root == project / BUILT_BUNDLE_RELPATH


def test_without_a_store_the_live_paper_has_no_claims(project):
    # Arrange
    _compile(project)
    # Act
    bundle = hub_resolver(_request()).source.load()
    # Assert
    assert bundle.claims == []


def test_newer_compile_rebuilds_the_bundle(project):
    # Arrange
    pdf = _compile(project, b"%PDF-1.4\n% first\n")
    hub_resolver(_request())
    built = project / BUILT_BUNDLE_RELPATH / "manuscript.pdf"
    os.utime(built, (1, 1))
    pdf.write_bytes(b"%PDF-1.4\n% second\n")
    # Act
    bundle = hub_resolver(_request()).source.load()
    # Assert
    assert bundle.manuscript_path.read_bytes() == b"%PDF-1.4\n% second\n"


def test_current_bundle_is_not_rebuilt(project):
    # Arrange
    _compile(project)
    hub_resolver(_request())
    marker = project / BUILT_BUNDLE_RELPATH / "kept.txt"
    marker.write_text("kept")
    # Act
    hub_resolver(_request())
    # Assert
    assert marker.exists()


def _api_refusal():
    """The api half resolves without building: the refusal it raised, or None."""
    try:
        hub_resolver(_request(), endpoint="api/dashboard")
    except BundleNotFound as exc:
        return exc
    return None


def test_api_calls_do_not_build_the_bundle(project):
    # Arrange
    _compile(project)
    # Act
    _api_refusal()
    # Assert
    assert not (project / BUILT_BUNDLE_RELPATH).exists()


def test_author_bundle_wins_over_the_compiled_manuscript(project):
    # Arrange
    _compile(project)
    author = project / "data/live_paper/bundle"
    author.mkdir(parents=True)
    (author / "manuscript.tex").write_text("\\documentclass{article}")
    (author / "claims.json").write_text("[]")
    # Act
    bundle = hub_resolver(_request()).source.load()
    # Assert
    assert bundle.root == author


def test_writer_bundle_wins_over_author_bundle_and_compiled_manuscript(project):
    # Arrange: SERI and other Writer flows publish under .scitex/writer.
    _compile(project)
    for relpath in (WRITER_BUNDLE_RELPATH, AUTHOR_BUNDLE_RELPATH):
        bundle = project / relpath
        bundle.mkdir(parents=True)
        (bundle / "manuscript.tex").write_text("\\documentclass{article}")
        (bundle / "claims.json").write_text("[]")
    # Act
    bundle = hub_resolver(_request()).source.load()
    # Assert
    assert bundle.root == project / WRITER_BUNDLE_RELPATH


def test_writer_bundle_is_not_rebuilt_from_the_compiled_manuscript(project):
    # Arrange
    _compile(project)
    writer = project / WRITER_BUNDLE_RELPATH
    writer.mkdir(parents=True)
    (writer / "manuscript.tex").write_text("\\documentclass{article}")
    (writer / "claims.json").write_text("[]")
    # Act
    hub_resolver(_request())
    # Assert
    assert not (project / BUILT_BUNDLE_RELPATH).exists()


def test_symlinked_compiled_pdf_counts_as_not_compiled(project, owner, tmp_path):
    # Arrange
    outside = tmp_path / "elsewhere.pdf"
    outside.write_bytes(b"%PDF-1.4\n% not the project's\n")
    pdf = Path(get_compiled_pdf_path(project))
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.symlink_to(outside)
    # Act
    html = _viewer_html(owner)
    # Assert
    assert 'data-empty-title="Your paper is not compiled yet"' in html


def test_symlinked_bundle_folder_is_never_written(project, owner, tmp_path):
    # Arrange
    _compile(project)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (project / ".scitex").mkdir(exist_ok=True)
    (project / ".scitex/live_paper").symlink_to(elsewhere, target_is_directory=True)
    # Act
    _viewer_html(owner)
    # Assert
    assert list(elsewhere.iterdir()) == []
