"""Remove what ended sessions leave behind (run from a systemd timer).

* A session whose job is gone: ``home/``, ``run/`` and ``job/`` (a batch
  program) are removed after ``SCRATCH_TTL``, but the log is kept.
* After ``LOG_TTL`` the whole session dir goes, along with its job record.
* A dir without a record (its submit failed) goes after ``SCRATCH_TTL``.

``shutil.rmtree`` is fd-based on Linux (``rmtree.avoids_symlink_attacks``),
so a symlink planted in a job's home cannot redirect the root deletion.
"""

from __future__ import annotations

import os
import re
import shutil
import time

from .config import Config
from .jobs import refresh_active, retry_requested_cancels
from .state import State

SCRATCH_TTL = 3600
LOG_TTL = 7 * 24 * 3600
_SID_RE = re.compile(
    r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z"
)


def sweep(cfg: Config, state: State, *, now: float | None = None) -> dict:
    if not shutil.rmtree.avoids_symlink_attacks:
        raise RuntimeError("refusing to sweep: rmtree is not symlink-safe here")
    now = time.time() if now is None else now
    counts = {"scratch_removed": 0, "sessions_removed": 0}
    retry_requested_cancels(cfg, state)  # unconfirmed scancels (re-review 2)
    refresh_active(cfg, state)  # squeue outside the lock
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
                shutil.rmtree(entry.path)
                data["jobs"].pop(entry.name, None)
                counts["sessions_removed"] += 1
            elif age > SCRATCH_TTL:
                for sub in ("home", "run", "job"):
                    path = os.path.join(entry.path, sub)
                    if os.path.isdir(path) and not os.path.islink(path):
                        shutil.rmtree(path)
                        counts["scratch_removed"] += 1
    return counts
