#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A local copy of the Writer template, so creating a project needs no network.

A new project's Writer workspace (the Recommended template IS one; Full and
"Initialize Writer" add one) is cloned from the scitex-writer template
repository. Cloned from GitHub on the request path, ``POST /new/`` took 10 s,
44 s and 60 s on dev (2026-12-16) and one creation failed outright: the same
fetch took 1-3 s most times and stalled for about 60 s now and then, on the
dev host and on the production host alike. The user watched a frozen form.

This module keeps a shallow bare copy of the template repository on the Hub's
own disk and hands creation a ``file://`` URL to it, so the clone is local
(well under a second). The copy is fetched off the request path:

* no copy yet (first creation after a deploy) -> creation uses the upstream
  URL as before, and a background fetch builds the copy;
* copy older than ``SCITEX_WRITER_TEMPLATE_MIRROR_REFRESH_SECONDS`` -> used,
  and a background fetch brings it up to date;
* copy older than ``SCITEX_WRITER_TEMPLATE_MIRROR_MAX_AGE_SECONDS`` (fetches
  have kept failing) -> not used; creation goes upstream until a fetch works.

An explicitly configured ``SCITEX_WRITER_TEMPLATE_URL`` always wins: a
deployment that names its own template source, and the tests (a local bare
repository), keep exactly what they configured.

``manage.py refresh_writer_template_mirror`` fetches synchronously (deploy
step or cron).
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from django.conf import settings

logger = logging.getLogger(__name__)

#: scitex-writer's own default, for an install that does not export it.
UPSTREAM_FALLBACK = "https://github.com/scitex-ai/scitex-writer.git"

#: Seconds one git command of a fetch may take before it is abandoned.
GIT_TIMEOUT_SECONDS = 300

#: Written into the copy after every successful fetch: when, and which refs.
STAMP_NAME = "scitex-hub-mirror.json"

_refresh_lock = threading.Lock()
_refresh_thread: Optional[threading.Thread] = None


def _setting(name: str):
    value = getattr(settings, name, None)
    return None if value in (None, "", "null") else value


def mirror_path() -> Path:
    return Path(
        _setting("SCITEX_WRITER_TEMPLATE_MIRROR")
        or Path(settings.BASE_DIR) / "data" / "cache" / "writer-template.git"
    )


def upstream_url() -> str:
    try:
        from scitex_writer._project._create import resolve_template_url

        return resolve_template_url()
    except ImportError:
        return os.environ.get("SCITEX_WRITER_TEMPLATE_URL") or UPSTREAM_FALLBACK


def wanted_refs() -> list[str]:
    """The template refs a creation may ask for, as Writer resolves them.

    The configured branch or tag; with neither, Writer's own default (its
    release tag) and the branch it falls back to when a copy lacks that tag.
    """
    refs = [
        ref
        for ref in (
            _setting("SCITEX_WRITER_TEMPLATE_BRANCH"),
            _setting("SCITEX_WRITER_TEMPLATE_TAG"),
        )
        if ref
    ]
    if refs:
        return refs
    try:
        from scitex_writer._project._create import (
            DEFAULT_TEMPLATE_BRANCH,
            default_template_ref,
        )

        return list(dict.fromkeys([default_template_ref()[0], DEFAULT_TEMPLATE_BRANCH]))
    except ImportError:
        return ["main"]


def _enabled() -> bool:
    return bool(getattr(settings, "SCITEX_WRITER_TEMPLATE_MIRROR_ENABLED", True))


def _stamp(mirror: Path) -> Optional[dict]:
    try:
        stamp = json.loads((mirror / STAMP_NAME).read_text())
    except (OSError, ValueError):
        return None
    return stamp if isinstance(stamp, dict) else None


def _usable_age(mirror: Path, refs: list[str]) -> Optional[float]:
    """Seconds since the copy was fetched, or None when it cannot serve ``refs``."""
    stamp = _stamp(mirror)
    if stamp is None or stamp.get("upstream") != upstream_url():
        return None
    # Fetched for these refs, and holding at least one of them (Writer falls
    # back from a missing release tag to its default branch by itself).
    if stamp.get("wanted") != list(refs) or not stamp.get("refs"):
        return None
    try:
        return max(0.0, time.time() - float(stamp["fetched_at"]))
    except (KeyError, TypeError, ValueError):
        return None


def writer_template_url() -> Optional[str]:
    """Where a new Writer workspace is cloned from; None means Writer's default.

    Cheap (one small file read): safe on the request path. Starts a
    background fetch when the local copy is missing or due a refresh.
    """
    configured = _setting("SCITEX_WRITER_TEMPLATE_URL")
    if configured:
        return configured
    if not _enabled():
        return None
    mirror = mirror_path()
    age = _usable_age(mirror, wanted_refs())
    refresh_every = float(
        getattr(settings, "SCITEX_WRITER_TEMPLATE_MIRROR_REFRESH_SECONDS", 3600)
    )
    max_age = float(
        getattr(settings, "SCITEX_WRITER_TEMPLATE_MIRROR_MAX_AGE_SECONDS", 7 * 86400)
    )
    if age is None or age > refresh_every:
        refresh_in_background()
    if age is None or age > max_age:
        return None
    return mirror.as_uri()


def writer_template_source() -> dict:
    """``{"template_url": ...}`` for a Writer clone; empty for Writer's default.

    Empty means no ``template_url`` keyword at all, so a scitex-writer older
    than the parameter keeps working.
    """
    url = writer_template_url()
    return {"template_url": url} if url else {}


def prepare_writer_template() -> None:
    """Warm the local copy (e.g. when the /new/ form opens); never blocks."""
    writer_template_url()


def refresh_in_background() -> bool:
    """Start one background fetch unless one is already running here."""
    global _refresh_thread
    with _refresh_lock:
        if _refresh_thread is not None and _refresh_thread.is_alive():
            return False
        _refresh_thread = threading.Thread(
            target=_refresh_quietly, name="writer-template-mirror", daemon=True
        )
        _refresh_thread.start()
        return True


def wait_for_background_refresh(timeout: float = 600.0) -> None:
    """For tests and the management command; requests never wait on it."""
    thread = _refresh_thread
    if thread is not None:
        thread.join(timeout)


def _refresh_quietly() -> None:
    try:
        refresh_mirror()
    except Exception:  # noqa: BLE001 - a failed fetch only means creation goes upstream
        logger.exception("Could not refresh the Writer template copy")


def _git(*args: str, cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
    env = {
        key: os.environ[key]
        for key in (
            "PATH",
            "HOME",
            "LANG",
            "LC_ALL",
            "TMPDIR",
            "HTTPS_PROXY",
            "NO_PROXY",
        )
        if key in os.environ
    }
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_SECONDS,
        env=env,
    )


def _check(result: subprocess.CompletedProcess, what: str) -> None:
    if result.returncode != 0:
        raise RuntimeError(f"{what} failed: {result.stderr.strip()[-500:]}")


def refresh_mirror() -> bool:
    """Fetch the wanted refs into the local copy; True when it was updated.

    One fetch at a time across processes (a lock file next to the copy); a
    caller that finds a fetch in progress returns False at once. Raises when
    git fails, so the management command can report it.
    """
    mirror = mirror_path()
    mirror.parent.mkdir(parents=True, exist_ok=True)
    upstream = upstream_url()
    refs = wanted_refs()
    with open(mirror.parent / f".{mirror.name}.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        started = time.monotonic()
        if not (mirror / "HEAD").is_file():
            _check(_git("init", "--quiet", "--bare", str(mirror)), "git init")
        # Clones from this copy use Writer's --filter=blob:none, whose
        # checkout then asks for blobs by id.
        _check(
            _git("config", "uploadpack.allowFilter", "true", cwd=mirror), "git config"
        )
        _check(
            _git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=mirror),
            "git config",
        )
        listing = _git("ls-remote", "--heads", "--tags", upstream, *refs)
        _check(listing, "git ls-remote")
        # ls-remote matches patterns by suffix (".../feature/main" for "main");
        # keep the refs named exactly.
        names = sorted(
            {
                name
                for name in (
                    line.split("\t", 1)[1]
                    for line in listing.stdout.splitlines()
                    if "\t" in line
                )
                if name.count("/") >= 2 and name.split("/", 2)[2] in refs
            }
        )
        found = sorted({name.split("/", 2)[2] for name in names})
        if not names:
            raise RuntimeError(f"none of the refs {refs} exist at {upstream}")
        _check(
            _git(
                "fetch",
                "--quiet",
                "--depth",
                "1",
                "--no-tags",
                "--force",
                upstream,
                *[f"+{name}:{name}" for name in names],
                cwd=mirror,
            ),
            "git fetch",
        )
        stamp = {
            "upstream": upstream,
            "wanted": refs,
            "refs": found,
            "fetched_at": time.time(),
        }
        tmp = mirror / f"{STAMP_NAME}.tmp"
        tmp.write_text(json.dumps(stamp))
        tmp.replace(mirror / STAMP_NAME)
        logger.info(
            "Writer template copy refreshed: %s %s in %.1f s",
            mirror,
            ",".join(found),
            time.monotonic() - started,
        )
        return True


# EOF
