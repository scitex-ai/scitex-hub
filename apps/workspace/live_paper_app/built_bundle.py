"""A project's Live Paper, built from its compiled Writer manuscript.

A project created from a template has no Live Paper bundle until something
writes one. The research template's ``make live-paper-build`` does that on
the command line; a web user only compiles in Writer. So when the viewer
opens a project, the Hub refreshes ``.scitex/live_paper/bundle`` from the
compiled ``manuscript.pdf`` and the project's Clew claims.

Ownership stays where it is (hub glue only):

* scitex-writer decides where the compiled PDF lives
  (``writer_workspace_layout.get_compiled_pdf_path``);
* scitex-clew writes the bundle in live-paper's contract
  (``scitex_clew.export_live_paper_bundle``: manuscript, claims.json,
  evidence-report.json, figures). live-paper never imports clew;
* the Hub binds the project's own Clew store for the call, like the MCP
  tools do (``mcp_api.store_bound``). Without a store the bundle carries
  the manuscript and no claims; nothing falls back to the server's store.

A bundle the author placed (``data/live_paper/bundle``, or at the project
root) always wins and is never rebuilt.
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import urlencode

logger = logging.getLogger(__name__)

#: Where the Hub writes the bundle it builds, relative to the project root.
BUILT_BUNDLE_RELPATH = ".scitex/live_paper/bundle"
#: An author-made bundle (research template) takes precedence.
AUTHOR_BUNDLE_RELPATH = "data/live_paper/bundle"
#: Bundles an author placed by hand: the research template's, or a bundle
#: laid out at the project root. Either one is shown as is, never rebuilt.
#: Writer-published bundle (SERI and other Writer flows), kept under .scitex.
WRITER_BUNDLE_RELPATH = ".scitex/writer/live-paper/bundle"
AUTHOR_BUNDLES = (WRITER_BUNDLE_RELPATH, AUTHOR_BUNDLE_RELPATH, ".")


class NotCompiled(Exception):
    """The project has no compiled manuscript yet."""


def writer_url(selection_id: str) -> str:
    """The Writer app opened on the project (same selector as the launcher)."""
    return f"/apps/writer/?{urlencode({'project': selection_id})}"


def compiled_manuscript(root: Path) -> Path:
    """The compiled Writer PDF inside ``root``; ``NotCompiled`` when absent.

    A PDF reached through a symbolic link, or resolving outside the project,
    counts as absent: the bundle must only ever copy the project's own file.
    """
    from apps.infra.project_app.services.writer_workspace_layout import (
        get_compiled_pdf_path,
    )

    pdf = Path(get_compiled_pdf_path(root))
    if not _plain_path_inside(root, pdf) or not pdf.is_file():
        raise NotCompiled
    return pdf


def refresh_built_bundle(request, selection_id: str, root: Path) -> None:
    """Rebuild the project's bundle when its compiled PDF is newer.

    Raises :class:`NotCompiled` when there is no compiled manuscript and no
    bundle of any kind to show. Build failures are logged and leave any
    previous bundle in place.
    """
    root = Path(root)
    if any((root / place / "claims.json").is_file() for place in AUTHOR_BUNDLES):
        return
    out = root / BUILT_BUNDLE_RELPATH
    try:
        manuscript = compiled_manuscript(root)
    except NotCompiled:
        if (out / "claims.json").is_file():
            return
        raise
    if not _plain_path_inside(root, out) or _is_current(out, manuscript):
        return
    try:
        _build(request, selection_id, root, manuscript, out)
    except Exception:  # noqa: BLE001 - the viewer keeps the previous bundle
        logger.exception("Live Paper build failed for project %s", selection_id)


def _is_current(out: Path, manuscript: Path) -> bool:
    built = out / "manuscript.pdf"
    try:
        return built.stat().st_mtime >= manuscript.stat().st_mtime
    except OSError:
        return False


def _build(request, selection_id: str, root: Path, manuscript: Path, out: Path):
    import scitex_clew
    from scitex_sdk.host import CapabilityUnavailable, store_access

    try:
        store = store_access(request, selection_id)
    except CapabilityUnavailable:
        store = None
    with scitex_clew.project_root(str(root)):
        if store is None:
            return scitex_clew.export_live_paper_bundle(
                out, manuscript=manuscript, project_root=root, claims=False
            )
        with scitex_clew.project_store(store.dsn, project_scope=store.project_scope):
            return scitex_clew.export_live_paper_bundle(
                out, manuscript=manuscript, project_root=root
            )


def _plain_path_inside(root: Path, path: Path) -> bool:
    """``path`` is under ``root`` and no existing component is a symlink."""
    root = Path(root)
    try:
        relative = Path(path).relative_to(root)
    except ValueError:
        return False
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            return False
    return True
