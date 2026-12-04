"""Group identical errors: one fingerprint per bug, not per occurrence.

fingerprint = sha256(source, exception type (or logger), normalised first
message line, top in-app frames as ``module:function``).

* Line numbers are deliberately NOT part of it, so a group survives unrelated
  edits to the same file.
* Normalising folds the parts of a message that change between occurrences of
  one bug -- ids, numbers, quoted names, emails, paths -- so "project 17 not
  found" and "project 42 not found" are one group.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable

TOP_FRAMES = 5

_RULES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>"),
    (re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE), "<url>"),
    (re.compile(r"'[^']*'|\"[^\"]*\""), "<str>"),
    (re.compile(r"(?:~|\.{0,2})?/(?:[\w.@+-]+/)*[\w.@+-]+"), "<path>"),
    (re.compile(r"\b[0-9a-fA-F]{8,}(?:-[0-9a-fA-F]{4,})*\b"), "<id>"),
    (re.compile(r"\d+"), "<n>"),
    (re.compile(r"\s+"), " "),
)


def normalize_message(message: str) -> str:
    """The stable part of a message's first line."""
    first = (message or "").strip().split("\n", 1)[0]
    for pattern, replacement in _RULES:
        first = pattern.sub(replacement, first)
    return first.strip()[:300]


def module_of(filename: str) -> str:
    """A stable, user-free module name for a frame's filename."""
    path = (filename or "").replace("\\", "/")
    for marker in ("site-packages/", "dist-packages/"):
        if marker in path:
            path = path.rsplit(marker, 1)[1]
            break
    else:
        for marker in ("/apps/", "/config/", "/src/"):
            if marker in path:
                head = marker.strip("/")
                path = (
                    (head + "/" + path.rsplit(marker, 1)[1])
                    if head != "src"
                    else path.rsplit(marker, 1)[1]
                )
                break
        else:
            path = path.rsplit("/", 1)[-1]
    if path.endswith(".py"):
        path = path[:-3]
    return path.replace("/", ".")


def is_in_app(filename: str) -> bool:
    path = (filename or "").replace("\\", "/")
    if "site-packages/" in path or "dist-packages/" in path:
        return "/scitex" in path
    return "/apps/" in path or "/config/" in path or "/src/scitex" in path


def top_frames(frames: Iterable[tuple[str, str]], n: int = TOP_FRAMES) -> list[str]:
    """``module:function`` of the ``n`` innermost in-app frames.

    ``frames`` is outermost-first ``(filename, function)``, as
    ``traceback.extract_tb`` yields. Falls back to the innermost frames of any
    kind when none is in-app (a pure third-party failure).
    """
    frames = list(frames)
    chosen = [f for f in frames if is_in_app(f[0])] or frames
    return [f"{module_of(fn)}:{func}" for fn, func in chosen[-n:]]


def compute(
    source: str,
    exc_type: str,
    logger_name: str,
    message: str,
    frames: list[str],
) -> str:
    parts = [
        source or "",
        exc_type or logger_name or "",
        normalize_message(message),
        *frames,
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
