"""Which files of a finished paper Writer turns into a paper, asked of Writer."""

from __future__ import annotations

from importlib.util import find_spec

#: Writer's part that takes a LaTeX paper (a ZIP) into a project.
_IMPORT = "scitex_writer._django.handlers.paper_import"


def writer_takes_a_zip(module: str = _IMPORT) -> bool:
    """Whether the installed scitex-writer brings a ZIP in as a paper."""
    try:
        return find_spec(module) is not None
    except ImportError:  # no Writer, or one without the package above it
        return False
