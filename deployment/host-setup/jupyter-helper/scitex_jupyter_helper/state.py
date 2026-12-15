"""The helper's own records: identities, projects and jobs it created.

These records are the helper's memory, so a request never has to carry a
path, a gid mapping or a job id. Each record type is one JSON file, rewritten
atomically under an exclusive lock. The state dir is root-owned, mode 0700.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path

FILES = ("identities", "projects", "jobs")


class State:
    def __init__(self, state_dir: Path):
        self.dir = state_dir

    @contextlib.contextmanager
    def locked(self):
        """Hold the state lock; yields a dict of record-type -> dict."""
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_path = self.dir / "lock"
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            data = {name: self._read(name) for name in FILES}
            before = json.dumps(data, sort_keys=True)
            yield data
            if json.dumps(data, sort_keys=True) != before:
                for name in FILES:
                    self._write(name, data[name])
        finally:
            os.close(fd)

    def _path(self, name: str) -> Path:
        return self.dir / f"{name}.json"

    def _read(self, name: str) -> dict:
        try:
            with open(self._path(name), encoding="utf-8") as fh:
                value = json.load(fh)
        except FileNotFoundError:
            return {}
        if not isinstance(value, dict):
            raise ValueError(f"corrupt state file {name}.json")
        return value

    def _write(self, name: str, value: dict) -> None:
        path = self._path(name)
        tmp = path.with_suffix(".json.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(value, fh, sort_keys=True, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
