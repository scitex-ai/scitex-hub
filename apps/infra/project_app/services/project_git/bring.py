"""Make a repository in a project's folder, or bring one in.

What is brought in is prepared beside the project and put in its place by renaming.
Nobody sees a half-copied ``.git``, and when something fails the project is as it
was before.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Iterator, Optional

from . import _login, _repository, _settings, address_of, run
from ._words import RepositoryRefused, one_line

logger = logging.getLogger(__name__)

#: A clone that is being made. One that was killed is removed a day later.
_MADE_HERE = ".hub-clone-"
#: The person's own files, while others take their place. Never removed unseen.
_KEPT = ".hub-kept-"
_A_DAY = 24 * 60 * 60


def _plain(args, *, login=None, **popen) -> subprocess.CompletedProcess:
    """``git`` for a repository that is not there yet, so without settings."""
    with tempfile.NamedTemporaryFile("w", prefix="hub-git-", suffix=".conf") as file:
        address = [a for a in map(str, args) if "://" in a or a.startswith("/")][:1]
        ways = _settings.transports(address) if args[0] == "clone" else ()
        ours = [s for s in _settings.OURS if s[0] != "core.bare"]
        nowhere = ("init.templatedir", "")
        file.write(_settings.written((*ours, nowhere, *ways)))
        file.flush()
        environment = {
            **_settings.PLAIN_ENVIRONMENT,
            "GIT_CONFIG_GLOBAL": file.name,
            "GIT_EXEC_PATH": _repository.programs(),
            **(_settings.with_login(login) if login else {}),
        }
        return subprocess.run(
            [_repository.real_git(), *map(str, args)],
            env=environment,
            capture_output=True,
            text=True,
            **popen,
        )


def _remove_killed(parent: Path) -> None:
    """Remove what a killed process has left of a clone. Nobody's own files."""
    with contextlib.suppress(OSError), os.scandir(parent) as entries:
        for entry in entries:
            if (
                entry.name.startswith(_MADE_HERE)
                and entry.is_dir(follow_symlinks=False)
                and entry.stat(follow_symlinks=False).st_mtime < time.time() - _A_DAY
            ):
                shutil.rmtree(entry.path, ignore_errors=True)


@contextlib.contextmanager
def beside(project: Path) -> Iterator[Path]:
    """An empty folder on the disk of *project*, gone afterwards.

    For something new only, never for a file of the person: when the process is
    killed, the folder stays and is removed later.
    """
    project = Path(_repository.in_the_data(project))
    project.parent.mkdir(parents=True, exist_ok=True)
    _remove_killed(project.parent)
    folder = Path(tempfile.mkdtemp(prefix=_MADE_HERE, dir=project.parent))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def create(project: Path, branch: str = "") -> None:
    """``git init`` in *project*, unless it has a ``.git`` already."""
    project = Path(_repository.in_the_data(project))
    if os.path.lexists(project / ".git"):
        return
    with beside(project) as folder:
        named = [f"--initial-branch={branch}"] if branch else []
        done = _plain(["init", "--quiet", *named, folder / "new"], timeout=30)
        if done.returncode:
            raise subprocess.CalledProcessError(
                done.returncode, "git init", done.stdout, done.stderr
            )
        with contextlib.suppress(FileExistsError):
            os.rename(folder / "new" / ".git", project / ".git")


def cannot_be_opened(folder: Path) -> bool:
    """Whether *folder* has a ``.git`` that the Hub does not open."""
    try:
        if not os.path.lexists(Path(_repository.in_the_data(folder), ".git")):
            return False
        with _repository.prepared(["rev-parse"], folder):
            return False
    except RepositoryRefused:
        return True


def clone_own(project, folder: Path, timeout: float) -> tuple[bool, str]:
    """The project's repository of our Git server into its folder.

    Every file that is there stays. The clone is made beside the project, so one
    that fails changes nothing. In a folder with files it adds the history and the
    files that are missing; a file that differs shows as changed.

    A ``.git`` that the Hub cannot open makes room for the new one, and is kept in it
    (``.git/before-<time>/git``): it may hold commits that are nowhere else.
    """
    address = address_of(project)
    if not address:
        return False, "no Git server"
    given = Path(folder)
    folder = Path(_repository.in_the_data(given))
    if folder != Path(_repository.in_the_data(given.parent), given.name):
        return False, "the project's folder is a link"
    old = folder / ".git"
    if os.path.lexists(old) and not cannot_be_opened(folder):
        return False, "the project has a history"
    with beside(folder) as near:
        new = near / "new"
        done = _plain(
            ["clone", "--no-recurse-submodules", "--", address, new],
            login=_login(address),
            timeout=timeout,
        )
        if done.returncode:
            return False, done.stderr
        if not folder.exists() or not any(folder.iterdir()):
            os.rename(new, folder)  # in the place of an empty folder, too
            return True, ""
        waiting = None
        if os.path.lexists(old):
            waiting = folder / time.strftime(".git-before-%Y%m%d-%H%M%S")
            os.rename(old, waiting)
        try:
            os.rename(new / ".git", old)
        except OSError:
            if waiting:
                os.rename(waiting, old)
            raise
        if waiting:
            # In a folder of its own: a link in ".git" itself is refused.
            kept = old / waiting.name.removeprefix(".git-")
            kept.mkdir()
            os.rename(waiting, kept / "git")
    missing = run(
        ["ls-files", "--deleted", "-z"], cwd=folder, capture_output=True, timeout=60
    ).stdout
    # Without "--force" it writes no file that exists, and not through a link.
    added = run(
        ["checkout-index", "-z", "--stdin"],
        cwd=folder,
        input=missing,
        capture_output=True,
        timeout=60,
    )
    if added.returncode:
        logger.warning(
            "Not every file of the repository could be added to %s: %s",
            one_line(folder),
            one_line(added.stderr.decode("utf-8", "replace")),
        )
    return True, ""


def put_in_place(prepared: Path, project: Path) -> None:
    """The content of *prepared* instead of that of *project*, ``.git`` in one step.

    Both are on one disk (:func:`beside`). *project* itself stays the same folder:
    an open terminal has it as its own.

    The old content waits in a folder of its own beside the project. It is removed
    only when everything has worked.
    """
    project = Path(_repository.in_the_data(project))
    aside = Path(tempfile.mkdtemp(prefix=_KEPT, dir=project.parent))
    old, new = [], []
    try:
        for name in sorted(os.listdir(project)):
            os.rename(project / name, aside / name)
            old.append(name)
        # The history last: a project with files and no history is a normal
        # one, a history whose files are missing looks like a deletion.
        names = sorted(os.listdir(prepared), key=lambda n: (n == ".git", n))
        for name in names:
            os.rename(Path(prepared, name), project / name)
            new.append(name)
    except BaseException:
        moves = [(project / name, Path(prepared, name)) for name in new]
        moves += [(aside / name, project / name) for name in old]
        for here, there in moves:
            try:
                os.rename(here, there)
            except OSError:
                logger.exception(
                    "%s could not be moved back to %s", one_line(here), one_line(there)
                )
        with contextlib.suppress(OSError):
            os.rmdir(aside)  # only when it is empty
        raise
    shutil.rmtree(aside, ignore_errors=True)


def bring_history(source: Path, project: Path) -> Optional[str]:
    """The branches and tags of *source* into *project*; what went wrong, or None.

    Through a file (``git bundle``): no Git runs in both repositories at once.
    """
    with tempfile.TemporaryDirectory(prefix="hub-git-") as folder:
        file = f"{folder}/history"
        some = run(
            ["for-each-ref", "--count=1", "refs/heads", "refs/tags"],
            cwd=source,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if some.returncode:
            return some.stderr
        if not some.stdout.strip():
            return None
        made = run(
            ["bundle", "create", "--quiet", file, "--branches", "--tags"],
            cwd=source,
            capture_output=True,
            text=True,
            timeout=600,
        )
        if made.returncode:
            return made.stderr
        got = run(
            ["fetch", "-q", "--no-tags", "--update-head-ok", "--no-recurse-submodules"]
            + ["hub-history", "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*"],
            cwd=project,
            to={"hub-history": file},
            capture_output=True,
            text=True,
            timeout=600,
        )
        return got.stderr if got.returncode else None


__all__ = [
    "RepositoryRefused",
    "beside",
    "bring_history",
    "cannot_be_opened",
    "clone_own",
    "create",
    "put_in_place",
]

# EOF
