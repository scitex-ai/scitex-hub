"""Remove what ended sessions leave behind (run from a systemd timer).

* A session whose job is gone: ``home/``, ``run/`` and ``job/`` (a batch
  program) are removed after ``SCRATCH_TTL``, but the log is kept.
* After ``LOG_TTL`` the whole session dir goes, along with its job record.
* A dir without a record (its submit failed) goes after ``SCRATCH_TTL``.

``shutil.rmtree`` is fd-based on Linux (``rmtree.avoids_symlink_attacks``),
so a symlink planted in a job's home cannot redirect the root deletion.

Deleting a large tree can take minutes, and every verb (cancel included)
waits on the state lock. So the lock is held only to decide and to
``rename`` each expired dir into ``<sessions_root>/.trash`` (same
filesystem, so the rename is atomic and instant); the trash is emptied after
the lock is released, including anything an interrupted sweep left there.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import time
import uuid
from pathlib import Path

from .config import Config
from .jobs import refresh_active, retry_requested_cancels
from .state import State

SCRATCH_TTL = 3600
LOG_TTL = 7 * 24 * 3600
TRASH = ".trash"
_SID_RE = re.compile(
    r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z"
)


def trash_dir(cfg: Config) -> Path:
    """``<sessions_root>/.trash``: a real dir owned by the helper, 0700."""
    path = cfg.sessions_root / TRASH
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
        raise RuntimeError(f"refusing to sweep: {path} is not the helper's own dir")
    os.chmod(path, 0o700)
    return path


def _to_trash(trash: Path, path: str, label: str) -> None:
    os.rename(path, trash / f"{label}-{uuid.uuid4().hex}")


def collect(cfg: Config, state: State, *, now: float) -> dict:
    """Under the state lock, move what has expired into the trash; delete nothing."""
    trash = trash_dir(cfg)
    counts = {"scratch_removed": 0, "sessions_removed": 0}
    with state.locked() as data:
        for entry in os.scandir(cfg.sessions_root):
            if (
                not _SID_RE.match(entry.name)
                or entry.is_symlink()
                or not entry.is_dir()
            ):
                continue
            record = data["jobs"].get(entry.name)
            if record is not None and record.get("active"):
                continue
            started = record["submitted_at"] if record else entry.stat().st_mtime
            age = now - started
            if age > LOG_TTL or (record is None and age > SCRATCH_TTL):
                _to_trash(trash, entry.path, entry.name)
                data["jobs"].pop(entry.name, None)
                counts["sessions_removed"] += 1
            elif age > SCRATCH_TTL:
                for sub in ("home", "run", "job"):
                    path = os.path.join(entry.path, sub)
                    if os.path.isdir(path) and not os.path.islink(path):
                        _to_trash(trash, path, f"{entry.name}-{sub}")
                        counts["scratch_removed"] += 1
    return counts


def empty_trash(cfg: Config) -> None:
    """Delete everything in the trash; called without the state lock."""
    trash = trash_dir(cfg)
    for entry in os.scandir(trash):
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path)
        else:
            os.unlink(entry.path)


def sweep(cfg: Config, state: State, *, now: float | None = None) -> dict:
    if not shutil.rmtree.avoids_symlink_attacks:
        raise RuntimeError("refusing to sweep: rmtree is not symlink-safe here")
    now = time.time() if now is None else now
    retry_requested_cancels(cfg, state)  # unconfirmed scancels (re-review 2)
    refresh_active(cfg, state)  # squeue outside the lock
    counts = collect(cfg, state, now=now)
    empty_trash(cfg)  # the lock is released: a cancel never waits on rmtree
    return counts
