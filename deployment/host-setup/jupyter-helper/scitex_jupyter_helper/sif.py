"""The container image must match the pinned sha256 in the config.

Hashing a multi-GB SIF on every submit is slow, so the verified digest is
cached against the file's identity ``(dev, ino, size, mtime_ns, ctime_ns)``.
Any change to the file (even a same-size rewrite updates ctime) forces a
re-hash. The image must also be root-owned and not group/other-writable.
"""

from __future__ import annotations

import hashlib
import os
import stat

from .config import Config
from .errors import HelperError

_cache: dict = {}


def _identity(st: os.stat_result) -> tuple:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def verify(cfg: Config, *, require_root_owner: bool | None = None) -> None:
    """Raise :class:`HelperError` unless the SIF matches ``cfg.sif_sha256``."""
    if require_root_owner is None:
        require_root_owner = os.geteuid() == 0
    try:
        fd = os.open(cfg.sif_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise HelperError("sif_missing", exc.strerror or "") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise HelperError("sif_not_regular")
        if require_root_owner and (
            st.st_uid != 0 or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        ):
            raise HelperError("sif_not_root_owned")
        key = (str(cfg.sif_path), _identity(st))
        if _cache.get(key) == cfg.sif_sha256:
            return
        digest = hashlib.sha256()
        with os.fdopen(os.dup(fd), "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() != cfg.sif_sha256:
            _cache.pop(key, None)
            raise HelperError("sif_checksum_mismatch")
        _cache.clear()
        _cache[key] = cfg.sif_sha256
    finally:
        os.close(fd)
