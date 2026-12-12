"""Copy a project, files and history, to another account or under a new name.

Operator, 2026-12-12 ("1B"): the owner of a project can give a full copy of it
to another account (or to themselves under a new name). The copy is a new,
independent, PRIVATE project owned by the target: its own Gitea repository
with the source's complete history (every branch and tag), and its own
working tree holding everything the source's tree holds, committed or not --
``data/``, Live Paper bundles, scratch files.

The source is only ever READ. Its history is fetched from the source
repository's path (git's local transport runs ``upload-pack`` there, which
writes nothing), and its working tree is walked and read; nothing under the
source is written, renamed or re-permissioned.

Rules, each pinned by ``tests/apps/project_app/test_project_copy.py``:

* owner only (:func:`plan_copy`): no one else can copy a project, and the
  target cannot pull a copy of someone else's project;
* the new name passes the project-name rule and is free in the target account;
* the target's project-count and storage quotas are checked against the
  copy's full size (working tree plus repository) before anything is made;
* the working-tree walk never follows a symlink. A symlink is recreated only
  when its text is relative and it resolves inside the project; any other
  symlink, a nested repository's ``.git``, and anything that is not a regular
  file or directory is left out and listed in ``ProjectCopy.skipped``;
* every file is opened with ``O_NOFOLLOW`` at both ends and written with
  ``O_EXCL`` under a fresh directory, so nothing can be redirected outside it;
* a failed copy removes everything it made (``discard_failed_creation``).

One ``ProjectCopy`` row per copy carries the progress the status page shows
and is the audit record afterwards.
"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import close_old_connections, transaction
from django.utils import timezone

from ..models import Project, ProjectCopy
from .project_creation import (
    discard_failed_creation,
    find_leftover,
    move_leftover_aside,
    user_project_path,
)

logger = logging.getLogger(__name__)

_CHUNK = 1024 * 1024
_SKIPPED_CAP = 200
_PROGRESS_EVERY_SECONDS = 1.0
_GIT_TIMEOUT = 60 * 30
GIB = 1024**3


class CopyRefused(Exception):
    """A copy that must not start; ``str()`` is safe to show the actor."""


@dataclass(frozen=True)
class _Entry:
    relative: str  # POSIX path relative to the project root
    kind: str  # "dir" | "file" | "symlink"
    size: int = 0
    link: str = ""  # symlink text, for kind == "symlink"


# ── planning (synchronous, in the request) ─────────────────────────────


def _source_root(project: Project) -> Path:
    if project.is_org_owned or getattr(project, "project_type", "local") != "local":
        raise CopyRefused("Only a personal project stored on the Hub can be copied.")
    root = user_project_path(project.owner, project.slug)
    if not root.is_dir() or root.is_symlink():
        raise CopyRefused("This project has no files on the Hub to copy yet.")
    return root


def _contained(base: Path, candidate: Path) -> Path:
    """``candidate`` normalised, if it lies strictly under ``base``; else raise.

    Every path this module writes or reads goes through here, so no name (a
    project name, a file name in the tree) can address anything outside the
    directory it belongs to.
    """
    root = os.path.normpath(str(base))
    path = os.path.normpath(str(candidate))
    if not path.startswith(root + os.sep):
        raise CopyRefused("A path in this project cannot be copied safely.")
    return Path(path)


def _inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def scan(root: Path) -> tuple[list[_Entry], list[dict]]:
    """Every entry the copy will make under ``root`` (no ``.git``), and the skips.

    Never follows a symlink; ``root`` itself must be a real directory.
    """
    entries: list[_Entry] = []
    skipped: list[dict] = []
    resolved_root = root.resolve()
    for base, dirs, names in os.walk(root, followlinks=False):
        here = Path(base)
        rel_here = here.relative_to(root)
        keep = []
        for name in sorted(dirs):
            path = here / name
            rel = (rel_here / name).as_posix()
            if name == ".git":
                if rel_here.parts:  # a nested repository's metadata
                    skipped.append({"path": rel, "reason": "nested repository data"})
                continue
            if path.is_symlink():
                _add_symlink(entries, skipped, root, resolved_root, path, rel)
                continue
            entries.append(_Entry(rel, "dir"))
            keep.append(name)
        dirs[:] = keep
        for name in sorted(names):
            path = here / name
            rel = (rel_here / name).as_posix()
            if not rel_here.parts and name == ".git":
                skipped.append({"path": rel, "reason": "git file (worktree link)"})
                continue
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                _add_symlink(entries, skipped, root, resolved_root, path, rel)
            elif stat.S_ISREG(info.st_mode):
                entries.append(_Entry(rel, "file", info.st_size))
            else:
                skipped.append({"path": rel, "reason": "not a regular file"})
    return entries, skipped


def _add_symlink(entries, skipped, root, resolved_root, path: Path, rel: str) -> None:
    link = os.readlink(path)
    target = (path.parent / link).resolve()
    if (
        os.path.isabs(link)
        or not _inside(resolved_root, target)
        or ".git" in target.relative_to(resolved_root).parts
    ):
        skipped.append({"path": rel, "reason": "symlink leaving the project"})
        return
    entries.append(_Entry(rel, "symlink", link=link))


def _tree_bytes(path: Path) -> int:
    total = 0
    for base, _dirs, names in os.walk(path, followlinks=False):
        for name in names:
            try:
                info = os.lstat(os.path.join(base, name))
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def _check_quotas(target_owner, incoming: int) -> None:
    from apps.infra.spend_app.services import gate, usage

    try:
        gate.require_new_project(target_owner)
        if not gate.has_account(target_owner):
            return
        total_gb = int(gate.effective_quotas(target_owner)["storage"]["total_gb"])
        used = usage.current_snapshot(target_owner).storage_bytes
    except gate.Refused as exc:
        raise CopyRefused(
            f"The target account cannot take a new project: {exc}"
        ) from exc
    if used + incoming > total_gb * GIB:
        raise CopyRefused(
            f"The copy ({incoming / GIB:.2f} GB) does not fit in the target "
            f"account's {total_gb} GB storage."
        )


def plan_copy(actor, source: Project, target_username: str, name: str) -> ProjectCopy:
    """Check everything, then record a pending copy. Raises :class:`CopyRefused`.

    Owner only: ``actor`` must own ``source``. A collaborator, the target, or
    anyone else is refused with the same message, so the answer does not
    reveal more than the project page already does.
    """
    from scitex_hub.project import validate_project_name

    if not getattr(actor, "is_authenticated", False) or source.owner_id != actor.pk:
        raise CopyRefused("Only the owner of a project can copy it.")
    root = _source_root(source)

    User = get_user_model()
    target_owner = User.objects.filter(
        username=(target_username or "").strip().lstrip("@"), is_active=True
    ).first()
    if target_owner is None:
        raise CopyRefused("There is no active account with that name.")

    name = (name or "").strip()
    valid, error = validate_project_name(name)
    if not valid:
        raise CopyRefused(error or "That name is not a valid project name.")
    if Project.objects.filter(owner=target_owner, slug=name).exists() or (
        Project.objects.filter(owner=target_owner, name=name).exists()
    ):
        raise CopyRefused("That account already has a project with this name.")
    if PendingCopies.target_taken(target_owner, name):
        raise CopyRefused("A copy with this name is already in progress.")

    entries, skipped = scan(root)
    files = [e for e in entries if e.kind == "file"]
    tree_bytes = sum(e.size for e in files)
    incoming = tree_bytes + _tree_bytes(root / ".git")
    _check_quotas(target_owner, incoming)

    record = ProjectCopy.objects.create(
        actor=actor,
        source=source,
        target_owner=target_owner,
        source_label=f"{source.owner.username}/{source.slug}",
        target_label=f"{target_owner.username}/{name}",
        files_total=len(files),
        bytes_total=tree_bytes,
        skipped=skipped[:_SKIPPED_CAP],
    )
    # Names live in the row; the log carries only numbers (no user text in logs).
    logger.info(
        "Project copy #%s planned by user %s (%d files, %d bytes)",
        record.pk,
        actor.pk,
        len(files),
        incoming,
    )
    return record


class PendingCopies:
    """A copy not yet finished reserves its target name."""

    @staticmethod
    def target_taken(target_owner, name: str) -> bool:
        return ProjectCopy.objects.filter(
            target_owner=target_owner,
            target_label=f"{target_owner.username}/{name}",
            status__in=[ProjectCopy.Status.PENDING, ProjectCopy.Status.RUNNING],
        ).exists()


# ── running (in a worker thread) ───────────────────────────────────────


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
    from .git_service import build_gitea_auth_env, sanitize_origin_url
    from .project_creation import gitea_is_configured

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


__all__ = ["CopyRefused", "plan_copy", "run_copy", "scan", "start_copy"]
