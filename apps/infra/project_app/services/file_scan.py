"""Every new or changed project file goes through our own ClamAV server.

Files arrive by upload, terminal, git and compute jobs, so a sweep looks at the
files on disk instead of at one way in. Celery runs :func:`sweep` every ten minutes.

* A file is scanned again when its path, size, modification time or change time
  differs. The change time is there because a program can set the modification
  time back, but not that one.
* One run is bounded in time and bytes (``SCITEX_HUB_FILE_SCAN_RUN_...``). What
  it scanned is remembered, so the next run goes on after it. Projects with a finding come first, with at most
  half of the run, then the project that waited longest.
* Once in ``SCITEX_HUB_FILE_SCAN_AGAIN_DAYS`` a project's files all count as
  new, because the signatures are newer (:func:`_turn_has_come`). The runs stay
  as large as they are, so this takes the time that is left in them.
* Only regular files under the project's directory are read. Links are not
  followed (each file is opened through its open directory, which cannot be
  swapped for a link meanwhile), and ``.git`` is skipped.
* A file that could not be scanned is never remembered as clean. It is written
  down with the reason and tried again after :data:`TRY_AGAIN`; when the
  scanner itself does not answer, the run ends.
* A finding stays until a scan finds the file clean, or the file is gone.
"""

from __future__ import annotations

import hashlib
import logging
import os
import stat
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.core.cache import cache
from django.db.models import Exists, F, OuterRef
from django.utils import timezone

from ..models import FileFinding, FileScan, Project
from ..models.file_scan import printable
from .file_finding_mail import tell_owner
from .file_findings import findings_of
from .filesystem.paths import get_project_root_path

logger = logging.getLogger(__name__)

#: In a very large project a run's time may be over before the walk reaches a
#: new file. It then still scans for this many seconds, so that it gets through.
_AT_LEAST_SECONDS = 5
#: A file that ClamAV would not scan is sent again after this many seconds.
TRY_AGAIN = 24 * 3600
#: At most this many files that could not be scanned are named per project.
_NAMED = 1000
_LEASE = "project_app.file_scan.lease"
_LEASE_SECONDS = 900
_NO_SERVER_LOGGED = "project_app.file_scan.no_server"
_KEY = 8
_DAY = 24 * 3600


@dataclass
class _Run:
    """One run: what it may still use, and what it did."""

    server: str
    until: float
    bytes_left: int
    down: bool = False
    done: dict = field(
        default_factory=lambda: dict.fromkeys(
            ("projects", "no_folder", "scanned", "found", "not_scanned"), 0
        )
    )

    @property
    def over(self) -> bool:
        return self.down or self.bytes_left <= 0 or time.monotonic() > self.until


def _key(path: bytes, info: os.stat_result) -> bytes:
    """Eight bytes that stand for this file as it is now."""
    state = f"\0{info.st_size} {info.st_mtime_ns} {info.st_ctime_ns}".encode()
    return hashlib.blake2b(path + state, digest_size=_KEY).digest()


def _files(root: str, unread: list):
    """``(relative path, stat, path to open)`` of every regular file.

    Directories and files that cannot be looked at are added to *unread*.
    """
    for folder, names, files, handle in os.fwalk(root, onerror=unread.append):
        names[:] = sorted(name for name in names if name != ".git")
        for name in sorted(files):
            try:
                info = os.stat(name, dir_fd=handle, follow_symlinks=False)
            except FileNotFoundError:
                continue
            except OSError as problem:
                unread.append(problem)
                continue
            if stat.S_ISREG(info.st_mode):
                path = os.path.relpath(os.path.join(folder, name), root)
                yield os.fsencode(path), info, f"/proc/self/fd/{handle}/{name}"


def _answers(server: str) -> bool:
    from scitex_security.virus_scan import ScanUnavailable, signatures

    try:
        return bool(signatures(server=server))
    except ScanUnavailable:
        return False


def _remember(project, path: bytes, name: str) -> None:
    """Record the finding. The owner hears again only when it is another one."""
    name = name[:255]
    row = FileFinding.objects.filter(project=project, path_bytes=path).first()
    if row is None:
        row = FileFinding(project=project, path_bytes=path)
    elif row.name != name:
        row.told_at = row.mail_tried_at = None
        row.found_at = timezone.now()
    row.name = name
    row.save()


def _turn_has_come(pk: int, since, days: int) -> bool:
    """Whether project *pk* is to be scanned again, last begun anew at *since*.

    Each project has its own day in a round of *days*, by its number, so the work
    is spread. A day on which it was not reached counts until it is.
    """
    if days <= 0:
        return False
    today = int(time.time() // _DAY)
    its_day = today - (today + pk) % days
    return since.timestamp() // _DAY < its_day


class _Turn:
    """One project's turn in a run."""

    def __init__(self, project, root: str, run: _Run):
        self.project, self.root, self.run = project, root, run
        self.row, _new = FileScan.objects.get_or_create(project=project)
        seen = bytes(self.row.seen)
        self.known = {seen[i : i + _KEY] for i in range(0, len(seen), _KEY)}
        days = settings.SCITEX_HUB_FILE_SCAN_AGAIN_DAYS
        if _turn_has_come(project.pk, self.row.since, days):
            self.known, self.row.since = set(), timezone.now()
        self.earlier = self.row.not_scanned
        self.visited: set[bytes] = set()
        self.present: set[bytes] = set()
        self.not_scanned: dict[str, dict] = {}
        self.unread: list[OSError] = []
        self.first_new_at: float | None = None

    def take(self) -> None:
        # First, so that a project whose turn breaks off is not next again.
        self.row.checked_at = timezone.now()
        self.row.save(update_fields=["checked_at"])
        finished = False
        try:
            finished = self._walk()
        finally:
            self._save(finished)

    def _walk(self) -> bool:
        """Scan what is new; ``False`` when the run ended before the project."""
        for path, info, source in _files(self.root, self.unread):
            self.present.add(path)
            key = _key(path, info)
            if key in self.known:
                self.visited.add(key)
            elif not self._waits(path, info, key):
                if self._time_is_over():
                    return False
                self._scan(path, info, key, source)
                if self.run.down:
                    return False
        return True

    def _time_is_over(self) -> bool:
        now = time.monotonic()
        if self.first_new_at is None:
            self.first_new_at = now
        until = max(self.run.until, self.first_new_at + _AT_LEAST_SECONDS)
        return self.run.bytes_left <= 0 or now > until

    def _waits(self, path: bytes, info: os.stat_result, key: bytes) -> bool:
        """Too large, or refused a short while ago and still the same file."""
        limit = settings.SCITEX_HUB_FILE_SCAN_MAX_MB * 1024 * 1024
        if info.st_size > limit:
            self._note(path, f"larger than {limit} bytes", large=True)
            return True
        note = self.earlier.get(printable(path))
        if not note or note["key"] != key.hex() or note["at"] < time.time() - TRY_AGAIN:
            return False
        self.not_scanned[printable(path)] = note
        return True

    def _note(
        self, path: bytes, why: str, key: bytes = b"", large: bool = False
    ) -> None:
        """Not scanned. With *key*, this same file waits before the next try."""
        self.run.done["not_scanned"] += 1
        self.not_scanned[printable(path)] = {
            "why": printable(os.fsencode(why))[:200],
            "key": key.hex(),
            "at": int(time.time()),
            "large": large,
        }

    def _scan(self, path: bytes, info: os.stat_result, key: bytes, source: str) -> None:
        from scitex_security.virus_scan import ScanUnavailable, scan_file

        cache.touch(_LEASE, _LEASE_SECONDS)
        self.run.bytes_left -= info.st_size
        try:
            result = scan_file(source, server=self.run.server)
        except ScanUnavailable as problem:
            if _answers(self.run.server):
                self._note(path, str(problem), key)
            else:
                self.run.down = True
                self._note(path, "the scanner did not answer")
            return
        self.run.done["scanned"] += 1
        try:
            after = os.stat(source, follow_symlinks=False)
        except FileNotFoundError:
            return
        # Written to while it was read: not remembered, so the next run scans it
        # again, and until then a finding stays.
        if _key(path, after) == key:
            self.visited.add(key)
        if not result.clean:
            self.run.done["found"] += 1
            _remember(self.project, path, result.name)
        elif key in self.visited:
            FileFinding.objects.filter(project=self.project, path_bytes=path).delete()

    def _save(self, finished: bool) -> None:
        if not finished:
            self.visited |= self.known
            self.not_scanned = {**self.earlier, **self.not_scanned}
        elif not self.unread:
            # Files that are gone are forgotten, with their findings.
            self.row.finished_at = timezone.now()
            for finding in FileFinding.objects.filter(project=self.project):
                if bytes(finding.path_bytes) not in self.present:
                    finding.delete()
        for problem in self.unread:
            where = os.fsencode(str(problem.filename or "."))
            self._note(where, f"cannot be read: {problem.strerror}")
        self.row.seen = b"".join(sorted(self.visited))
        # The large ones first: the project page tells how many they are.
        notes = sorted(self.not_scanned.items(), key=lambda n: not n[1].get("large"))
        self.row.not_scanned = dict(notes[:_NAMED])
        self.row.save(update_fields=["finished_at", "seen", "since", "not_scanned"])
        self.run.done["projects"] += 1


@contextmanager
def _alone():
    """Whether this is the only sweep.

    A lease in the shared cache, renewed before every file: when a worker is
    killed it runs out by itself. (Not a PostgreSQL session lock: the pooler
    gives each transaction another connection.)
    """
    mine = uuid.uuid4().hex
    got = cache.add(_LEASE, mine, timeout=_LEASE_SECONDS)
    try:
        yield got
    finally:
        if got and cache.get(_LEASE) == mine:
            cache.delete(_LEASE)


def _in_order() -> tuple[list[int], list[int]]:
    """Projects with a finding, and the others; the longest waiting first."""
    rows = list(
        Project.objects.filter(project_type="local", preparing=False)
        .annotate(held=Exists(FileFinding.objects.filter(project=OuterRef("pk"))))
        .order_by(F("file_scan__checked_at").asc(nulls_first=True), "pk")
        .values_list("pk", "held")
    )
    return [pk for pk, held in rows if held], [pk for pk, held in rows if not held]


def _scan_project(pk: int, run: _Run) -> None:
    project = Project.objects.select_related("owner", "org_owner").filter(pk=pk).first()
    if project is None:
        return
    root = get_project_root_path(project.owner, project)
    if root is None:
        run.done["no_folder"] += 1
        return
    _Turn(project, os.path.realpath(root), run).take()
    tell_owner(project, findings_of(project))


def _scan_projects(pks: list[int], run: _Run) -> None:
    for pk in pks:
        if run.over:
            return
        try:
            _scan_project(pk, run)
        except SoftTimeLimitExceeded:
            raise
        except Exception:  # one odd project does not stop the others
            logger.exception("the files of project %s were not all scanned", pk)


def sweep(*, seconds: float | None = None, max_bytes: int | None = None) -> dict:
    """Scan what is new or changed, within the bounds; say what was done."""
    if seconds is None:
        seconds = settings.SCITEX_HUB_FILE_SCAN_RUN_SECONDS
    if max_bytes is None:
        max_bytes = settings.SCITEX_HUB_FILE_SCAN_RUN_MB * 1024 * 1024
    server = settings.SCITEX_SECURITY_CLAMD
    if not server:
        if cache.add(_NO_SERVER_LOGGED, 1, timeout=None):
            logger.warning(
                "project files are not scanned: SCITEX_SECURITY_CLAMD names no server"
            )
        return {"state": "no server"}
    cache.delete(_NO_SERVER_LOGGED)
    if not _answers(server):
        logger.error("project files are not scanned: ClamAV does not answer")
        return {"state": "scanner down"}
    with _alone() as alone:
        if not alone:
            return {"state": "already running"}
        # At most half for the projects with a finding: one of them that keeps
        # changing must not keep the others from ever being scanned.
        start, half = time.monotonic(), max_bytes // 2
        run = _Run(server, start + seconds / 2, half)
        held, others = _in_order()
        _scan_projects(held, run)
        run.until, run.bytes_left = start + seconds, run.bytes_left + max_bytes - half
        _scan_projects(others, run)
    if run.done["no_folder"]:
        logger.warning(
            "not scanned: %d projects have no folder that this worker can see",
            run.done["no_folder"],
        )
    if run.down:
        logger.error("the scan of project files broke off: ClamAV does not answer")
    if run.done["found"]:
        logger.warning("the scan of project files found something: %s", run.done)
    return {"state": "scanner down" if run.down else "ok", **run.done}


# EOF
