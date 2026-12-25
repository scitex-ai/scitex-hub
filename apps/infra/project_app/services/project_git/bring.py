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
from pathlib import Path
from typing import Iterator, Optional

from . import _login, _repository, _settings, address_of, run
from ._words import RepositoryRefused

logger = logging.getLogger(__name__)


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


@contextlib.contextmanager
def beside(project: Path) -> Iterator[Path]:
    """An empty folder on the disk of *project*, gone afterwards."""
    project = Path(project)
    project.parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=".hub-new-", dir=project.parent))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def create(project: Path, branch: str = "") -> None:
    """``git init`` in *project*, unless it has a ``.git`` already."""
    project = Path(project)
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


def clone_own(project, folder: Path, timeout: float) -> tuple[bool, str]:
    """The project's repository of our Git server into its folder.

    Every file that is there stays. The clone is made beside the project, so one
    that fails changes nothing. In a folder with files it adds the history and the
    files that are missing; a file that differs shows as changed.
    """
    address = address_of(project)
    if not address:
        return False, "no Git server"
    folder = Path(folder)
    if folder.is_symlink():
        return False, "the project's folder is a link"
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
        os.rename(new / ".git", folder / ".git")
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
            folder,
            added.stderr.decode("utf-8", "replace")[:500],
        )
    return True, ""


def put_in_place(prepared: Path, project: Path) -> None:
    """The content of *prepared* instead of that of *project*, ``.git`` in one step.

    Both are on one disk (:func:`beside`). *project* itself stays the same folder:
    an open terminal has it as its own.
    """
    with beside(project) as aside:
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
        except OSError:
            for name in new:
                os.rename(project / name, Path(prepared, name))
            for name in old:
                os.rename(aside / name, project / name)
            raise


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
    "clone_own",
    "create",
    "put_in_place",
]

# EOF
