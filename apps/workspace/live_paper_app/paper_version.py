"""The paper's version from its project repository's tags (Live Paper's ``paper-version/1``).

The hub keeps a git repository per project; Live Paper shows where the paper
stands against its tags, like ``git describe --tags``, but never reads a
repository itself. This adapter reads the tags and hands Live Paper the record
(``BundleContext.paper_version``). Tag names are passed as written, in tag-date
order (newest first): no semver parsing, no meaning read into them.

Read-only git queries with a short timeout; the repository's own config cannot
run anything (``core.fsmonitor`` off, no system config, no prompts). A missing
or unreadable repository gives ``None`` (Live Paper then keeps its own notice).
"""

from __future__ import annotations

import dataclasses
import os
import re
import subprocess
import time
from pathlib import Path

SCHEMA = "paper-version/1"
#: Tags listed under the label, newest first.
MAX_TAGS = 50
_GIT_TIMEOUT = 3
#: Seconds a project's record is reused (the reader asks once per request).
_TTL = 30
_cache: dict[str, tuple[float, dict | None]] = {}
_DESCRIBE = re.compile(r"(?P<tag>.+)-(?P<changes>\d+)-g[0-9a-f]+")


def _git(root: Path, *args: str) -> str | None:
    env = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
    }
    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                f"safe.directory={root}",
                "-c",
                "core.fsmonitor=false",
                "-C",
                str(root),
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT,
            env=env,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def read_paper_version(root: Path) -> dict | None:
    """The ``paper-version/1`` record of the repository at *root*, or None."""
    root = Path(root)
    if not (root / ".git").exists():
        return None
    if _git(root, "rev-parse", "-q", "--verify", "HEAD") is None:
        return {"schema": SCHEMA, "tag": None, "changes": 0, "tags": []}
    described = _git(root, "describe", "--tags", "--long", "--abbrev=40")
    match = _DESCRIBE.fullmatch(described or "")
    if match:
        tag, changes = match["tag"], int(match["changes"])
    else:
        tag, count = None, _git(root, "rev-list", "--count", "HEAD")
        changes = int(count) if count and count.isdigit() else 0
    listed = (
        _git(
            root,
            "for-each-ref",
            "refs/tags",
            "--sort=-creatordate",
            f"--count={MAX_TAGS}",
            "--format=%(refname:short)%09%(creatordate:iso-strict)",
        )
        or ""
    )
    tags = []
    for line in listed.splitlines():
        name, _, date = line.partition("\t")
        if name:
            tags.append({"name": name, "date": date})
    return {"schema": SCHEMA, "tag": tag, "changes": changes, "tags": tags}


def paper_version(root: Path) -> dict | None:
    """:func:`read_paper_version`, reused for a few seconds per project."""
    key = str(root)
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < _TTL:
        return hit[1]
    record = read_paper_version(Path(root))
    _cache[key] = (now, record)
    return record


def version_context(root: Path) -> dict:
    """``BundleContext`` keyword arguments carrying the record, when Live Paper takes it.

    An older Live Paper (before ``paper_version``) gets nothing, so the hub
    runs with either release.
    """
    from scitex_live_paper import BundleContext

    if "paper_version" not in {f.name for f in dataclasses.fields(BundleContext)}:
        return {}
    record = paper_version(root)
    return {"paper_version": record} if record is not None else {}
