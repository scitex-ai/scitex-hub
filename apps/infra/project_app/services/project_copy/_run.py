"""Running a copy, in a worker thread: the new project, its history, its files."""

from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
import threading
import time
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone

from ...models import Project, ProjectCopy
from ..project_creation import (
    discard_failed_creation,
    find_leftover,
    move_leftover_aside,
    user_project_path,
)
from ._common import (
    _CHUNK,
    _GIT_TIMEOUT,
    _PROGRESS_EVERY_SECONDS,
    _SKIPPED_CAP,
    CopyRefused,
    _contained,
    _source_root,
    check_findings,
    scan,
)

logger = logging.getLogger(__name__)


def start_copy(record: ProjectCopy) -> None:
    """Run ``record`` after the current transaction commits.

    In a thread by default, so a large copy never holds the request; inline
    when ``settings.PROJECT_COPY_INLINE`` is set (tests, management commands).
    """

    def launch():
        if getattr(settings, "PROJECT_COPY_INLINE", False):
            run_copy(record.pk)
            return
        threading.Thread(
            target=_run_in_thread,
            args=(record.pk,),
            daemon=True,
            name=f"copy-{record.pk}",
        ).start()

    transaction.on_commit(launch)


def _run_in_thread(copy_id: int) -> None:
    close_old_connections()
    try:
        run_copy(copy_id)
    finally:
        close_old_connections()


def _git(args: list[str], cwd: Path, env: dict | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=_GIT_TIMEOUT,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()[:200]}")
    return result.stdout.strip()


def _source_head(root: Path) -> tuple[str, str]:
    """``(branch, commit)`` the source is on; read-only git queries."""
    branch = subprocess.run(
        ["git", "symbolic-ref", "-q", "--short", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()
    commit = subprocess.run(
        ["git", "rev-parse", "-q", "--verify", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()
    return branch, commit


def _create_target(record: ProjectCopy, source: Project) -> tuple[Project, Path]:
    owner = record.target_owner
    name = record.target_label.split("/", 1)[1]
    path = _contained(
        user_project_path(owner, "x").parent, user_project_path(owner, name)
    )
    leftover = find_leftover(owner, name)
    if leftover is not None:
        move_leftover_aside(owner, leftover)
    project = Project(
        name=name,
        slug=name,
        title=source.title,
        description=source.description or f"Copy of {record.source_label}",
        owner=owner,
        visibility="private",
    )
    # The repository is created and cloned by the post_save signal; the copy,
    # not the template scaffold, fills it.
    project._template_scaffold_pending = True
    project.save()
    if not (path / ".git").exists():  # no Gitea here (tests, a Gitea outage)
        path.mkdir(parents=True, exist_ok=True)
        _git(["init", "-q"], cwd=path)
        project.git_clone_path = str(path)
        project.directory_created = True
        project.save(update_fields=["git_clone_path", "directory_created"])
    return project, path


def _bring_history(source_root: Path, dest: Path, branch: str) -> None:
    _git(
        [
            "fetch",
            "-q",
            "--no-tags",
            "--update-head-ok",
            "--no-recurse-submodules",
            str(source_root),
            "+refs/heads/*:refs/heads/*",
            "+refs/tags/*:refs/tags/*",
        ],
        cwd=dest,
    )
    if branch:
        _git(["symbolic-ref", "HEAD", f"refs/heads/{branch}"], cwd=dest)
    if (
        subprocess.run(
            ["git", "rev-parse", "-q", "--verify", "HEAD"],
            cwd=dest,
            capture_output=True,
            timeout=60,
        ).returncode
        == 0
    ):
        _git(["reset", "-q"], cwd=dest)  # index = HEAD; the tree comes next


def _clear_tree(dest: Path) -> None:
    """Empty the new working tree (the fresh clone's README etc.), keep .git."""
    for child in dest.iterdir():
        if child.name == ".git":
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()


def _copy_file(src: Path, dst: Path) -> int:
    flags_in = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    flags_out = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd_in = os.open(src, flags_in)
    try:
        info = os.fstat(fd_in)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(f"{src} changed while copying")
        fd_out = os.open(dst, flags_out, stat.S_IMODE(info.st_mode) & 0o777 | 0o600)
        try:
            written = 0
            while chunk := os.read(fd_in, _CHUNK):
                os.write(fd_out, chunk)
                written += len(chunk)
        finally:
            os.close(fd_out)
        os.utime(dst, ns=(info.st_atime_ns, info.st_mtime_ns), follow_symlinks=False)
        return written
    finally:
        os.close(fd_in)


def _copy_tree(record: ProjectCopy, source_root: Path, dest: Path) -> None:
    entries, skipped = scan(source_root)
    record.skipped = skipped[:_SKIPPED_CAP]
    record.files_total = sum(1 for e in entries if e.kind == "file")
    record.bytes_total = sum(e.size for e in entries if e.kind == "file")
    record.save(update_fields=["skipped", "files_total", "bytes_total"])
    last = time.monotonic()
    for entry in entries:
        rel = PurePosixPath(entry.relative)
        if rel.is_absolute() or ".." in rel.parts:
            continue  # cannot come from a directory walk; refused anyway
        out = _contained(dest, dest.joinpath(*rel.parts))
        if entry.kind == "dir":
            out.mkdir(mode=0o755)
        elif entry.kind == "symlink":
            os.symlink(entry.link, out)
        else:
            src = _contained(source_root, source_root.joinpath(*rel.parts))
            record.bytes_done += _copy_file(src, out)
            record.files_done += 1
            if time.monotonic() - last >= _PROGRESS_EVERY_SECONDS:
                record.save(update_fields=["files_done", "bytes_done"])
                last = time.monotonic()
    record.save(update_fields=["files_done", "bytes_done"])


def _push(dest: Path) -> None:
    from ..git_service import build_gitea_auth_env, sanitize_origin_url
    from ..project_creation import gitea_is_configured

    if not gitea_is_configured():
        return
    remotes = subprocess.run(
        ["git", "remote"], cwd=dest, capture_output=True, text=True, timeout=60
    ).stdout.split()
    if "origin" not in remotes:
        return
    env = build_gitea_auth_env()
    # The new repository only holds Gitea's README commit: replace it.
    _git(["push", "-q", "origin", "+refs/heads/*:refs/heads/*"], cwd=dest, env=env)
    _git(["push", "-q", "origin", "+refs/tags/*:refs/tags/*"], cwd=dest, env=env)
    sanitize_origin_url(dest)


def run_copy(copy_id: int) -> ProjectCopy:
    """Do the copy recorded as ``copy_id``; never raises (the row says how it went)."""
    record = ProjectCopy.objects.select_related("source", "target_owner").get(
        pk=copy_id
    )
    if record.status != ProjectCopy.Status.PENDING:
        return record
    record.status = ProjectCopy.Status.RUNNING
    record.save(update_fields=["status"])
    project, dest = None, None
    try:
        source = record.source
        if source is None or record.target_owner is None:
            raise CopyRefused("The source project or the target account is gone.")
        check_findings(source, record.target_owner)
        source_root = _source_root(source)
        branch, commit = _source_head(source_root)
        record.source_head = commit
        record.save(update_fields=["source_head"])
        project, dest = _create_target(record, source)
        if commit:
            _bring_history(source_root, dest, branch)
        _clear_tree(dest)
        _copy_tree(record, source_root, dest)
        _push(dest)
        record.target = project
        record.status = ProjectCopy.Status.DONE
    except Exception as exc:  # the row is the report; undo what was made
        logger.exception("Project copy #%s failed", copy_id)
        record.status = ProjectCopy.Status.FAILED
        record.error = (
            str(exc) if isinstance(exc, CopyRefused) else "The copy could not finish."
        )[:300]
        if dest is not None:
            discard_failed_creation(project, dest)
    record.finished_at = timezone.now()
    record.save()
    logger.info("Project copy #%s %s", record.pk, record.status)
    return record
