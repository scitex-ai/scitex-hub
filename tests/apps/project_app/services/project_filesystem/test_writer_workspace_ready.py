"""Project creation readies the Writer workspace instead of only testing a path.

``initialize_scitex_writer_template`` used to compute ``<root>/.scitex/writer``
and report failure when it was absent, so a research-template project opened
as a 404 in Writer (scitex-template#84). It now delegates to
``scitex_writer.ensure_workspace`` and reports ready only when the manuscript
directory the Writer opens exists. Real directories, real scitex-writer.

Since scitex-writer 2.49 a workspace counts as complete when it carries the
document scaffold (``01_manuscript/base.tex``); a workspace holding only
manuscript text (``00_shared/``) gets the scaffold installed from a template
clone. The complete workspaces below carry the scaffold, so no template is
fetched. The not-ready one holds no manuscript content at all, which
``ensure_workspace`` returns unchanged, so it never gains a manuscript
directory (and nothing is fetched either).
"""

from pathlib import Path

from apps.infra.project_app.services.project_filesystem.template_ops import (
    ensure_writer_workspace,
)


def _complete_workspace(root: Path) -> Path:
    workspace = root / ".scitex" / "writer"
    (workspace / "00_shared").mkdir(parents=True)
    (workspace / "00_shared" / "title.tex").write_text("\\title{Kept}\n")
    (workspace / "01_manuscript" / "contents").mkdir(parents=True)
    (workspace / "01_manuscript" / "base.tex").write_text("% scaffold\n")
    return workspace


def test_a_complete_workspace_is_reported_ready(tmp_path):
    # Arrange
    workspace = _complete_workspace(tmp_path)
    # Act
    ready = ensure_writer_workspace(tmp_path)
    # Assert
    assert ready == workspace


def test_readying_a_complete_workspace_keeps_the_authors_text(tmp_path):
    # Arrange
    workspace = _complete_workspace(tmp_path)
    # Act
    ensure_writer_workspace(tmp_path)
    # Assert
    assert (workspace / "00_shared" / "title.tex").read_text() == "\\title{Kept}\n"


def test_a_workspace_without_manuscript_content_is_not_ready(tmp_path):
    # Arrange
    workspace = tmp_path / ".scitex" / "writer"
    workspace.mkdir(parents=True)
    (workspace / "notes.txt").write_text("not a manuscript\n")
    # Act
    ready = ensure_writer_workspace(tmp_path)
    # Assert
    assert ready is None


def test_a_manuscript_folder_whose_main_file_is_missing_is_not_ready(tmp_path):
    # Arrange: a folder stands in the main file's place, so no scaffold can be put there
    workspace = _complete_workspace(tmp_path)
    (workspace / "01_manuscript" / "base.tex").unlink()
    (workspace / "01_manuscript" / "base.tex").mkdir()
    # Act
    ready = ensure_writer_workspace(tmp_path)
    # Assert
    assert ready is None
