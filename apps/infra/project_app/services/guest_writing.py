"""Where a guest account may change files: one rule for every way of writing.

Hidden files are for the members of a project; what is in them (settings,
scripts of tools and apps) is not a guest's to change. So a guest who may edit
changes everything except a path with a part that starts with a dot. The paper
is the exception: Writer keeps it in ``.scitex/writer``, and there a guest
reaches its text, its references and its figures, nothing else.

Asked with the path as it was sent, before anything is read or written.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from django.utils.translation import gettext_lazy as _

from .guest_access import is_guest

REFUSED = _(
    "As a guest you cannot change files or folders whose name starts with a dot, "
    "nor what is in them. The text and the figures of the paper are open to you."
)

_PAPER = (".scitex", "writer")
#: ``<document>/contents/...``: what a person writes. A compile makes the rest.
_DOCUMENTS = frozenset({"01_manuscript", "02_supplementary", "03_revision"})
_SHARED = frozenset({"title.tex", "authors.tex", "keywords.tex", "journal_name.tex"})
_TEXT_AND_FIGURES = frozenset(
    ".tex .bib .csv .png .jpg .jpeg .tif .tiff .pdf .svg .eps".split()
)
#: Belongs to Writer although it lies among the contents: its LaTeX settings.
_OF_WRITER = "latex_styles"


def refuses(user, project_path, *paths: str) -> bool:
    """Whether *user* is a guest account and one of *paths* is not open to it.

    *paths* are relative to the project. A link counts as itself and as what it
    leads to; a folder counts with everything in it.
    """
    if not is_guest(user):
        return False
    root = os.path.realpath(project_path)
    return any(not _is_open(root, path) for path in paths)


def _is_open(root: str, path: str) -> bool:
    # Nothing is looked at before it is known to lie inside the project.
    inside = root + os.sep
    entry = os.path.normpath(os.path.join(root, path.strip()))
    if not entry.startswith(inside) or not _is_open_name(entry[len(inside) :]):
        return False
    real = os.path.realpath(entry)
    if not real.startswith(inside) or not _is_open_name(real[len(inside) :]):
        return False
    return os.path.islink(entry) or not _holds_hidden(Path(entry))


def _is_open_name(relative: str) -> bool:
    place = PurePosixPath(relative)
    if place.is_absolute() or not place.parts or ".." in place.parts:
        return False
    if not any(part.startswith(".") for part in place.parts):
        return True
    return place.parts[:2] == _PAPER and _is_of_the_paper(place.parts[2:])


def _is_of_the_paper(parts: tuple[str, ...]) -> bool:
    """Below ``.scitex/writer``: a text, a reference list or a figure."""
    if len(parts) < 2 or any(part.startswith(".") for part in parts):
        return False
    folder, inner, name = parts[0], parts[1], parts[-1]
    ending = PurePosixPath(name).suffix.lower()
    if folder == "00_shared":
        in_references = len(parts) == 3 and inner == "bib_files" and ending == ".bib"
        return in_references or (len(parts) == 2 and name in _SHARED)
    return (
        folder in _DOCUMENTS
        and len(parts) > 2
        and inner == "contents"
        and _OF_WRITER not in parts
        and ending in _TEXT_AND_FIGURES
    )


def _holds_hidden(folder: Path) -> bool:
    """Whether a folder has something hidden in it. ``.gitkeep`` is nobody's."""
    return any(
        name.startswith(".") and name != ".gitkeep"
        for _base, folders, names in os.walk(folder)
        for name in (*folders, *names)
    )
