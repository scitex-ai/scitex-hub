"""Take the made things out of the project: all of them, or none."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from django.db import transaction
from django.utils.translation import gettext as _

from .. import project_reset, project_work
from ..project_reset import ResetUnavailable, run_git
from ..safe_move import look, make_folder_like, move, open_folder
from . import _kept, _made
from ._made import and_above
from ._plan import look_through, project_folder

logger = logging.getLogger(__name__)

COMMIT_MESSAGE = "Start over, keep sources"


class NothingToTake(Exception):
    """The things to take are not there, or have to stay now. Nothing changed."""


class StartOverFailed(Exception):
    """A step failed. The text says whether everything is back in its place."""


def start_over(project, user, paths: list[str] | None = None) -> dict:
    """Take the things at *paths* away (the caller checked ``may_start_over``).

    Without *paths*: everything but what was published. Nothing is changed when
    this raises ``ProjectBusy``, :class:`NothingToTake` (one of the things is
    no longer there, or has to stay now) or ``FolderClosed`` (the Hub may not
    change a folder).
    """
    with project_work.alone(project.pk), project_folder(project) as (root, folder):
        plan = look_through(root, folder, _made.app_made())
        offered = {t.path: t for t in (*plan.goes, *plan.published)}
        wanted = [t.path for t in plan.goes] if paths is None else sorted(set(paths))
        if not wanted:
            raise NothingToTake(_("There is nothing to take away."))
        if not set(wanted) <= set(offered):
            raise NothingToTake(
                _("The project has changed meanwhile. Look at the list again.")
            )
        # What was not picked stays, also when it lies inside something picked.
        staying = {t.path for t in plan.stays} | (set(offered) - set(wanted))
        for path in wanted:
            closed = _made.closed_folder(folder, path, staying)
            if closed is not None:
                raise _kept.FolderClosed(closed)
        things = [offered[path] for path in wanted]
        run, record = _kept.new_run(project, user, things, staying)
        moved: set[str] = set()
        try:
            with open_folder(run / "files") as kept:
                for path in wanted:
                    _take(folder, path, kept, staying, moved)
            if not moved:
                raise NothingToTake(_("There is nothing to take away."))
            with transaction.atomic():
                archived = project_reset.start_new_conversation(project, user)
                record["commit"] = _record_in_git(root, folder, run, moved, user)
                _kept.write_record(run, record)
        except NothingToTake:
            _kept.put_back(root, folder, run)
            raise
        except BaseException as problem:
            logger.exception("project %s: starting over failed", project.pk)
            raise StartOverFailed(_undo(root, folder, run)) from problem
    logger.info("project %s starts over: %s, %d", project.pk, run.name, len(moved))
    return {**_kept.summary(run, record), "archived_conversations": archived}


def _undo(root: Path, folder: int, run: Path) -> str:
    """Put everything back; what to tell the user about it."""
    try:
        _kept.put_back(root, folder, run)
    except Exception:  # noqa: BLE001 - the user is told, and it stays listed
        logger.exception("%s could not be put back whole", run)
        return _(
            "This did not work. Some files could not be put back at once; "
            "they are kept, and you can bring them back from the list."
        )
    return _("This did not work. Everything is back in its place.")


def _take(folder: int, path: str, kept: int, staying: set[str], moved: set) -> None:
    """Move the thing at *path* to the same place in *kept*."""
    if not moved.isdisjoint(and_above(path)):
        return  # it went with something it lies in
    *parents, name = path.split("/")
    for depth in range(len(parents)):
        with (
            open_folder(folder, parents[:depth]) as old,
            open_folder(kept, parents[:depth]) as new,
        ):
            make_folder_like(old, parents[depth], new)
    with open_folder(folder, parents) as old, open_folder(kept, parents) as new:
        _take_entry(old, name, new, path, staying, moved)


def _take_entry(source, name, target, path, staying: set[str], moved: set) -> None:
    if path in staying:
        return
    if not any(stay.startswith(path + "/") for stay in staying):
        move(source, name, target)
        moved.add(path)
        return
    # Something in it stays: take the rest, one by one.
    make_folder_like(source, name, target)
    with open_folder(source, [name]) as old, open_folder(target, [name]) as new:
        for child in sorted(os.listdir(old)):
            _take_entry(old, child, new, f"{path}/{child}", staying, moved)


# --------------------------------------------------------------------------
# git
# --------------------------------------------------------------------------


def _record_in_git(root: Path, folder: int, run: Path, moved: set[str], user) -> str:
    """One commit of the tracked files that went; its id, "" when there were none."""
    from apps.infra.project_app.views.repository.api.git_utils import git_identity_env

    if look(folder, ".git") is None:
        return ""

    def gone(listing: str) -> bytes:
        """The files of a ``-z`` listing that went, as a list for git."""
        names = [p for p in listing.split("\0") if p]
        went = [p for p in names if not moved.isdisjoint(and_above(p))]
        return b"\0".join(os.fsencode(path) for path in went)

    chosen = run / "tracked"
    these = (f"--pathspec-from-file={chosen}", "--pathspec-file-nul")
    env = {**git_identity_env(user), "GIT_LITERAL_PATHSPECS": "1"}
    commit = ""
    try:
        run_git(root, "rev-parse", "--verify", "--quiet", "HEAD")
        committed = gone(run_git(root, "ls-tree", "-r", "-z", "--name-only", "HEAD"))
    except ResetUnavailable:
        committed = b""  # no commit yet
    if committed:
        chosen.write_bytes(committed)
        text = f"SciTeX Hub keeps what went for {_kept.KEPT_DAYS} days."
        run_git(
            root,
            *("commit", "--quiet", "--no-verify", "--no-gpg-sign", "--only", *these),
            *("-m", COMMIT_MESSAGE, "-m", text),
            env=env,
        )
        commit = run_git(root, "rev-parse", "HEAD").strip()
    staged = gone(run_git(root, "ls-files", "-z"))
    if staged:  # added, but never committed
        chosen.write_bytes(staged)
        run_git(root, "rm", "--cached", "--quiet", *these, env=env)
    chosen.unlink(missing_ok=True)
    return commit


# EOF
