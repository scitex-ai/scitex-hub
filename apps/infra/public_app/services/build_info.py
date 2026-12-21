"""Which commit this server process is running.

Agents compare it with develop (scripts/deploy/check-deploy-lag.sh) to notice a
server left on an old build. The answer is read once, when this module is
imported at startup, and cached: the code on disk can move under a running
process, but what matters is the code that was loaded.

Sources, in order:
  1. ``SCITEX_HUB_COMMIT`` env var, for images built without a ``.git``.
  2. ``<BASE_DIR>/.git``, read as files (no ``git`` subprocess). ``.git`` may be
     a directory or a ``gitdir: ...`` file (worktrees, mounted checkouts).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

ENV_VAR = "SCITEX_HUB_COMMIT"
_SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
_MAX_SYMREF_DEPTH = 5


def _sha(value: str) -> str:
    value = value.strip().lower()
    return value if _SHA_RE.match(value) else ""


def _git_dirs(base_dir: Path) -> tuple[Path, Path] | None:
    """Return (gitdir, commondir); they differ for a linked worktree."""
    dot_git = base_dir / ".git"
    if dot_git.is_dir():
        git_dir = dot_git
    elif dot_git.is_file():
        line = dot_git.read_text().strip()
        if not line.startswith("gitdir:"):
            return None
        git_dir = Path(line[len("gitdir:") :].strip())
        if not git_dir.is_absolute():
            git_dir = base_dir / git_dir
    else:
        return None
    common_file = git_dir / "commondir"
    common_dir = git_dir
    if common_file.is_file():
        common_dir = Path(common_file.read_text().strip())
        if not common_dir.is_absolute():
            common_dir = git_dir / common_dir
    return git_dir, common_dir


def _packed_ref(common_dir: Path, ref: str) -> str:
    packed = common_dir / "packed-refs"
    if not packed.is_file():
        return ""
    for line in packed.read_text().splitlines():
        if line.startswith(("#", "^")):
            continue
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[1].strip() == ref:
            return _sha(parts[0])
    return ""


def _resolve(git_dir: Path, common_dir: Path, content: str) -> str:
    for _ in range(_MAX_SYMREF_DEPTH):
        content = content.strip()
        if not content.startswith("ref:"):
            return _sha(content)
        ref = content[len("ref:") :].strip()
        loose = next(
            (d / ref for d in (git_dir, common_dir) if (d / ref).is_file()), None
        )
        if loose is None:
            return _packed_ref(common_dir, ref)
        content = loose.read_text()
    return ""


def _from_git(base_dir: Path) -> str:
    dirs = _git_dirs(base_dir)
    if dirs is None:
        return ""
    git_dir, common_dir = dirs
    head = git_dir / "HEAD"
    if not head.is_file():
        return ""
    return _resolve(git_dir, common_dir, head.read_text())


def _default_base_dir() -> Path:
    try:
        from django.conf import settings

        return Path(settings.BASE_DIR)
    except Exception:
        return Path(__file__).resolve().parents[4]


def _compute(base_dir: Path | None, env: Mapping[str, str]) -> dict:
    try:
        commit = _sha(env.get(ENV_VAR, ""))
        if commit:
            return {"commit": commit, "source": "env"}
        commit = _from_git(Path(base_dir) if base_dir else _default_base_dir())
        if commit:
            return {"commit": commit, "source": "git"}
    except Exception:
        pass
    return {"commit": "", "source": "none"}


_STARTUP = _compute(None, os.environ)


def running_commit(
    base_dir: Path | str | None = None, env: Mapping[str, str] | None = None
) -> dict:
    """Return ``{"commit": <full sha or "">, "source": "env"|"git"|"none"}``.

    With no arguments this is the value read at startup. Passing ``base_dir`` or
    ``env`` computes it afresh from those (for tests and tools). Never raises.
    """
    if base_dir is None and env is None:
        return dict(_STARTUP)
    return _compute(
        Path(base_dir) if base_dir is not None else None,
        env if env is not None else os.environ,
    )
