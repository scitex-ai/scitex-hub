"""A new paper comes from the installed scitex-writer unless a template is named."""

import os
import sys
from pathlib import Path

import pytest

from apps.infra.project_app.services.project_filesystem.template_ops import (
    ensure_writer_workspace,
)
from apps.infra.project_app.services.writer_template import writer_template

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "workspace" / "writer_app")
)
from _local_template import MARKER, build_local_writer_template  # noqa: E402


@pytest.fixture(name="nothing_named")
def _nothing_named(settings):
    settings.SCITEX_WRITER_TEMPLATE_BRANCH = None
    settings.SCITEX_WRITER_TEMPLATE_TAG = None
    settings.SCITEX_WRITER_TEMPLATE_URL = None
    return settings


@pytest.fixture(name="no_git_fetch")
def _no_git_fetch():
    """Git refuses every address, so a clone of any template would fail."""
    before = os.environ.get("GIT_ALLOW_PROTOCOL")
    os.environ["GIT_ALLOW_PROTOCOL"] = "none"
    yield
    if before is None:
        del os.environ["GIT_ALLOW_PROTOCOL"]
    else:
        os.environ["GIT_ALLOW_PROTOCOL"] = before


def test_the_settings_name_no_template():
    # Arrange
    named = {k for k in os.environ if k.startswith("SCITEX_WRITER_TEMPLATE_")}
    # Act
    template = writer_template()
    # Assert
    assert named or template == {}


@pytest.mark.parametrize("setting", ["BRANCH", "TAG", "URL"])
@pytest.mark.parametrize("none", ["", "  ", "null", " NULL ", "None", "none", None])
def test_an_empty_name_is_no_name(nothing_named, setting, none):
    # Arrange
    setattr(nothing_named, f"SCITEX_WRITER_TEMPLATE_{setting}", none)
    # Act
    template = writer_template()
    # Assert
    assert template == {}


def test_only_what_is_named_is_handed_on(nothing_named):
    # Arrange
    nothing_named.SCITEX_WRITER_TEMPLATE_TAG = "v1"
    # Act
    template = writer_template()
    # Assert
    assert template == {"tag": "v1"}


def test_a_paper_is_made_without_fetching_anything(
    nothing_named, no_git_fetch, tmp_path
):
    # Arrange
    root = tmp_path / "project"
    root.mkdir()
    # Act
    workspace = ensure_writer_workspace(root)
    # Assert
    assert workspace and (workspace / "01_manuscript" / "base.tex").is_file()


def test_a_minimal_project_is_made_without_fetching_anything(
    nothing_named, no_git_fetch, tmp_path
):
    # Arrange
    from scitex_template import clone_template_result

    root = tmp_path / "project"
    # Act
    outcome = clone_template_result(
        "minimal", str(root), git_strategy="child", **writer_template()
    )
    # Assert
    assert outcome and list(root.rglob("01_manuscript/base.tex")), outcome.reason


def test_a_named_template_is_cloned(nothing_named, tmp_path):
    # Arrange
    nothing_named.SCITEX_WRITER_TEMPLATE_URL = str(
        build_local_writer_template(tmp_path / "upstream")
    )
    root = tmp_path / "project"
    root.mkdir()
    # Act
    ensure_writer_workspace(root)
    # Assert
    assert list(root.rglob(MARKER))
