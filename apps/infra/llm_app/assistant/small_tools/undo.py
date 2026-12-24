"""「戻して」: the paragraphs written here, as they were before the last change.

A sentence that takes a paragraph out must have one that brings it back. Before
every change the paragraphs of the Results that were written here are kept in
:data:`FILE`; undoing swaps them with what stands there now, so a second 「戻して」
returns. The author's own text around them is never touched.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from . import results_paragraph as text_of
from .front_matter import AUTHORS, TITLE

logger = logging.getLogger(__name__)

FILE = ".scitex/assistant/paper_before.json"

_BACK = re.compile(
    r"戻(?:して|せ|したい|そう)|復元|取り消(?:して|したい)|やっぱり(?:いる|必要|残)|元通り"
    r"|\bundo\b|\bput (?:it|that) back\b|\bbring (?:it|that) back\b|\brestore\b",
    re.IGNORECASE,
)


#: Something else than the paper is to come back.
_OTHER = re.compile(
    r"ファイル|データ|表|図|画像|プロジェクト|会話|\b(?:files?|data|table|figure|project)\b",
    re.IGNORECASE,
)


def asked_for(message: str) -> bool:
    text = message or ""
    return bool(_BACK.search(text)) and not _OTHER.search(text)


def _path(root: Path) -> Path | None:
    path = root / FILE
    inside = path.parent.resolve().is_relative_to(root.resolve())
    return path if inside and not path.is_symlink() else None


def keep(root: Path, section: str, files: dict[str, str] | None = None) -> None:
    """Keep the paragraphs of *section*, the text before a change, and the whole
    *files* of the paper (title, authors) that the change replaces."""
    from apps.infra.hub_api._files import write_atomically

    path = _path(root)
    if path is None:
        logger.warning("no undo in %s: its folder is a link", root.name)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = {"paragraphs": text_of.blocks(section), "files": files or {}}
    write_atomically(path, json.dumps(kept, ensure_ascii=False).encode("utf-8"))


def kept_files(root: Path) -> dict[str, str]:
    """The files of the paper that the last change replaced."""
    path = _path(root)
    try:
        found = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return {}
    files = found.get("files") if isinstance(found, dict) else None
    known = (TITLE, AUTHORS)
    return {f: str(files[f]) for f in known if f in files} if files else {}


def kept(root: Path) -> dict[str, str] | None:
    """The paragraphs before the last change; None when there was none."""
    path = _path(root)
    try:
        found = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return None
    paragraphs = found.get("paragraphs") if isinstance(found, dict) else None
    if not isinstance(paragraphs, dict):
        return None
    return {str(name): str(text) for name, text in paragraphs.items()}


def as_before(section: str, before: dict[str, str]) -> str:
    """*section* with the paragraphs *before* in place of those written since."""
    for name in text_of.blocks(section):
        if name not in before:
            section = text_of.without_block(section, name)
    for name, block in before.items():
        section = text_of.with_block(section, name, block)
    return section


# EOF
