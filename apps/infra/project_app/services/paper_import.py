"""Which files of a finished paper Writer takes over, asked of the installed Writer.

``scitex_writer.migration.PAPER_SUFFIXES`` names the endings of the files its
import takes, ``(".zip", ".docx")`` for example. A Writer without that name
takes over none, and the pages say so; with it they offer the import by
themselves.
"""

from __future__ import annotations


def paper_suffixes() -> tuple[str, ...]:
    try:
        from scitex_writer.migration import PAPER_SUFFIXES
    except ImportError:
        return ()
    return tuple(PAPER_SUFFIXES)
