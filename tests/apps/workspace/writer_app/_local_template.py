"""A local scitex-writer template repository, so Writer tests never clone over the network.

``WriterService`` clones a new workspace from ``settings.SCITEX_WRITER_TEMPLATE_URL``
(falling back to the public GitHub template). Unit tests point that setting at
the bare repository built here: real ``git``, real clone, no network.

The repository carries the directories scitex-writer checks for on attach and
both ``main`` and ``develop`` branches, because the configured template branch
differs between deployments.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

#: File present only in this local template: a workspace holding it was
#: cloned from here, not from the network.
MARKER = "00_shared/.local-writer-template"

_LAYOUT = (
    MARKER,
    "00_shared/.gitkeep",
    "01_manuscript/contents/.gitkeep",
    "02_supplementary/contents/.gitkeep",
    "03_revision/contents/.gitkeep",
    "scripts/.gitkeep",
)


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.org", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
    )


def build_local_writer_template(root: Path) -> Path:
    """Create a bare template repository under ``root`` and return its path."""
    work = root / "writer-template-work"
    work.mkdir(parents=True)
    _git("init", "-b", "main", cwd=work)
    for relative in _LAYOUT:
        path = work / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    _git("add", ".", cwd=work)
    _git("commit", "-m", "local writer template", cwd=work)
    _git("branch", "develop", cwd=work)
    bare = root / "writer-template.git"
    _git("clone", "--bare", str(work), str(bare), cwd=root)
    return bare
