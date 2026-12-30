"""Run Git in a project's folder with the settings of the Hub.

How it works
------------
Git takes the settings of a repository from its *common* folder, and that folder
can be named apart from the repository (``GIT_COMMON_DIR``, as in a linked
worktree). For each call the Hub makes a small one outside the project: its own
``config`` and no hooks, and links to the project's objects and refs. ``HEAD``,
the index and a merge under way stay in the project's ``.git``. So Git never opens
the project's ``config``, and nothing can change between a check and the use.

* A project lies below one of the folders the Hub keeps projects in.
* Only ``<project>/.git`` is used, and only when it is a real folder. Git does not
  search, neither upwards nor inside.
* The project, its ``.git`` and the linked folders are used through open folders
  (``/proc/self/fd``).
* A repository inside the project (a submodule) has settings of its own. When Git
  asks for its state, the program ``git`` of :func:`programs` answers "unchanged".

Of Django it needs the settings only (``config.data_roots``).
"""

from __future__ import annotations

import atexit
import contextlib
import functools
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Iterator, Mapping, Optional

from . import _settings
from ._words import RepositoryRefused

#: Commands that talk to another machine. Every other one has no transport at all.
TRANSFERS = frozenset({"fetch", "pull", "push", "ls-remote"})
#: Commands that may write settings, which then belong into the project's file.
_CHANGE_SETTINGS = frozenset({"config", "remote", "push", "branch", "checkout"})
#: Neither has a use in the Hub, and both start other programs or repositories.
_NOT_HERE = frozenset({"submodule", "worktree", "daemon", "difftool", "mergetool"})
_LINKED = ("objects", "refs", "logs", "info")
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


@functools.lru_cache(maxsize=1)
def real_git() -> str:
    """The installed Git, not a program of the same name put before it."""
    found = shutil.which("git", path="/usr/bin:/usr/local/bin:/bin")
    if not found:
        raise FileNotFoundError("git")
    return found


@functools.lru_cache(maxsize=1)
def _programs_of(pid: int) -> str:
    """A folder with Git's own programs, and a ``git`` for the ones it starts."""
    core = subprocess.run(
        [real_git(), "--exec-path"],
        capture_output=True,
        text=True,
        env=_settings.PLAIN_ENVIRONMENT,
        check=True,
    ).stdout.strip()
    folder = Path(tempfile.mkdtemp(prefix="hub-git-programs-"))
    atexit.register(_remove, str(folder), pid)
    with os.scandir(core) as entries:
        for entry in entries:
            if entry.name != "git":
                os.symlink(entry.path, folder / entry.name)
    inner = folder / "git"
    inner.write_text(
        "#!/bin/sh\n"
        "# Git enters a repository inside the project with GIT_DIR=.git\n"
        'if [ "$GIT_DIR" = .git ]; then\n'
        '    [ "$1" = status ] && exit 0\n'
        '    echo "fatal: another repository inside the project" >&2\n'
        "    exit 128\n"
        "fi\n"
        f'exec "{real_git()}" "$@"\n',
        encoding="utf-8",
    )
    inner.chmod(0o755)
    return str(folder)


def _remove(folder: str, pid: int) -> None:
    if os.getpid() == pid:  # not in a process that was forked meanwhile
        shutil.rmtree(folder, ignore_errors=True)


def programs() -> str:
    folder = _programs_of(os.getpid())
    if not os.path.exists(f"{folder}/git"):  # somebody has cleaned the folder
        _programs_of.cache_clear()
        folder = _programs_of(os.getpid())
    return folder


def in_the_data(folder) -> str:
    """The real path of *folder*, which lies where the Hub keeps projects.

    Raises for every other one, before anything there is looked at.
    """
    from config.data_roots import project_roots

    real = os.path.realpath(folder)
    for root in project_roots():
        if real.startswith(os.path.realpath(root) + os.sep):
            return real
    raise RepositoryRefused("outside", "the folder is not among the projects")


def _open_folder(name, inside: Optional[int] = None) -> int:
    try:
        return os.open(name, _FOLDER, dir_fd=inside)
    except FileNotFoundError:
        raise
    except OSError as error:
        raise RepositoryRefused("link", f"{name} is not a folder") from error


def _plain_entries(folder: int, name: str, depth: int) -> None:
    """Raise when something in *folder* is neither a file nor a folder."""
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                if depth:
                    below = _open_folder(entry.name, folder)
                    try:
                        _plain_entries(below, f"{name}/{entry.name}", depth - 1)
                    finally:
                        os.close(below)
            elif not entry.is_file(follow_symlinks=False):
                raise RepositoryRefused("link", f"{name}/{entry.name} is a link")


def _check(git_dir: int, folders: Mapping[str, int]) -> None:
    """The project's ``.git`` leads nowhere else."""
    _plain_entries(git_dir, ".git", 0)
    for name, depth in (("refs", 40), ("logs", 40), ("objects", 1), ("info", 0)):
        if name in folders:
            _plain_entries(folders[name], f".git/{name}", depth)
    for name in ("info/alternates", "info/http-alternates"):
        with contextlib.suppress(FileNotFoundError, NotADirectoryError):
            if os.stat(name, dir_fd=folders["objects"]).st_size:
                raise RepositoryRefused("link", "its objects are in another repository")


def _open_file(git_dir: int, name: str):
    """The file *name* of the project's ``.git``, open; ``None`` when there is none."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        file = os.open(name, flags, dir_fd=git_dir)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise RepositoryRefused("link", f".git/{name} is a link") from error
    if not stat.S_ISREG(os.fstat(file).st_mode):
        os.close(file)
        raise RepositoryRefused("link", f".git/{name} is not a file")
    return os.fdopen(file, "rb")


def read_config(git_dir: int, name: str = "config") -> bytes:
    """The bytes of the project's settings file; none when there is no file."""
    handle = _open_file(git_dir, name)
    if handle is None:
        return b""
    with handle:
        return handle.read(_settings.LARGEST + 1)


def write_config(git_dir: int, content: bytes) -> None:
    """Write the settings file in place: its owner and mode stay as they are.

    A missing one is made for the Hub alone and then gets the mode of ``HEAD``
    beside it: whoever reads the repository in the terminal reads both.
    """
    flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        try:
            file = os.open("config", flags, dir_fd=git_dir)
        except FileNotFoundError:
            new = flags | os.O_CREAT | os.O_EXCL
            file = os.open("config", new, 0o600, dir_fd=git_dir)
            beside = os.stat("HEAD", dir_fd=git_dir, follow_symlinks=False)
            os.fchmod(file, stat.S_IMODE(beside.st_mode) & ~stat.S_IWOTH)
    except OSError as error:
        raise RepositoryRefused("link", ".git/config is a link") from error
    with os.fdopen(file, "wb") as handle:
        state = os.fstat(file)
        if not stat.S_ISREG(state.st_mode) or state.st_nlink > 1:
            raise RepositoryRefused("link", ".git/config is a link")
        handle.write(content)
        handle.truncate()


@contextlib.contextmanager
def _open_project(project: Path) -> Iterator[tuple[int, int]]:
    """The project and its own ``.git``, open. Raises when it has none, or a link."""
    real = in_the_data(project)
    try:
        root = os.open(real, _FOLDER)
    except OSError as error:
        raise RepositoryRefused("none", f"no folder {project}") from error
    try:
        # The folder that is open is the one that was asked for.
        if os.readlink(f"/proc/self/fd/{root}") != real:
            raise RepositoryRefused("link", "the folder was exchanged")
        try:
            git_dir = _open_folder(".git", root)
        except FileNotFoundError as error:
            raise RepositoryRefused("none", "no .git") from error
        try:
            yield root, git_dir
        finally:
            os.close(git_dir)
    finally:
        os.close(root)


@contextlib.contextmanager
def git_folder(project: Path) -> Iterator[int]:
    """The project's own ``.git``, open. Raises when it has none, or a link."""
    with _open_project(project) as (_, git_dir):
        yield git_dir


def command_of(args) -> str:
    """The name of the command among the arguments of ``git``."""
    waiting = iter(args)
    for arg in waiting:
        if arg in ("-c", "-C", "--git-dir", "--work-tree", "--exec-path"):
            if arg != "-c":
                raise RepositoryRefused("option", f"{arg} is not used here")
            next(waiting, None)
        elif not arg.startswith("-"):
            return arg
    return ""


@functools.lru_cache(maxsize=1)
def _empty_folder(pid: int) -> str:
    folder = tempfile.mkdtemp(prefix="hub-git-none-")
    atexit.register(_remove, folder, pid)
    return folder


@contextlib.contextmanager
def prepared(
    args,
    project,
    *,
    addresses: Optional[Mapping[str, str]] = None,
    login: Optional[tuple[str, str]] = None,
    env: Optional[Mapping[str, str]] = None,
) -> Iterator[tuple[list[str], dict]]:
    """``(argv, options)`` for :mod:`subprocess`: ``git *args`` in *project*.

    Valid inside the ``with``. ``addresses``: the remotes a transfer may use, by
    name, with the address the Hub itself knows for each. Without them a transfer
    is refused. ``login``: the setting that carries the credential; only a transfer
    gets it. ``env``: who makes a commit; anything else in it is left out.
    """
    args = [os.fspath(a) if isinstance(a, os.PathLike) else str(a) for a in args]
    project = Path(project).absolute()
    command = command_of(args)
    transfer = command in TRANSFERS
    if command in _NOT_HERE:
        raise RepositoryRefused("option", f"git {command} is not used here")
    if transfer and not addresses:
        raise RepositoryRefused("address", "no address of this server")
    git = real_git()
    environment = {**_settings.PLAIN_ENVIRONMENT, **_settings.from_caller(env)}

    with _open_project(project) as (root, git_dir), tempfile.TemporaryDirectory(
        prefix="hub-git-"
    ) as common:
        folders: dict[str, int] = {}
        try:
            for name in _LINKED:
                with contextlib.suppress(FileNotFoundError):
                    folders[name] = _open_folder(name, git_dir)
            if "objects" not in folders or "refs" not in folders:
                raise RepositoryRefused("none", ".git is not a repository")
            _check(git_dir, folders)

            content = read_config(git_dir)
            settings = _settings.of_the_project(content, git)
            settings += _settings.of_the_work_tree(
                content, lambda: read_config(git_dir, "config.worktree"), git
            )
            more = ()
            if transfer:
                settings = _only(settings, addresses)
                more = _settings.transports(addresses.values())
            for name, folder in folders.items():
                os.symlink(f"/proc/self/fd/{folder}", f"{common}/{name}")
            for name in ("packed-refs", "shallow"):
                os.symlink(f"/proc/self/fd/{git_dir}/{name}", f"{common}/{name}")
            text = _settings.for_git(settings, _empty_folder(os.getpid()), more)
            config = Path(common, "config")
            config.write_text(text, encoding="utf-8")
            Path(common, "HEAD").write_text("ref: refs/heads/.none\n")

            environment.update(
                GIT_DIR=f"/proc/self/fd/{git_dir}",
                GIT_COMMON_DIR=common,
                GIT_WORK_TREE=".",
                GIT_EXEC_PATH=programs(),
            )
            if transfer and login:
                environment.update(_settings.with_login(login))
            yield (
                [git, *args],
                {
                    "cwd": f"/proc/self/fd/{root}",
                    "env": environment,
                    "pass_fds": (root, git_dir, *folders.values()),
                },
            )
            if command in _CHANGE_SETTINGS:
                _keep(git_dir, content, text, config.read_bytes(), git, transfer)
        finally:
            for folder in folders.values():
                os.close(folder)


def _only(settings, addresses: Mapping[str, str]):
    """The settings with no other remotes than *addresses*."""
    kept = [
        (key, value)
        for key, value in settings
        if not key.startswith("remote.") or key.endswith(".fetch")
    ]
    return (*kept, *((f"remote.{n}.url", a) for n, a in addresses.items()))


def _keep(git_dir, content: bytes, before: str, after: bytes, git, transfer) -> None:
    """Bring what the command has set into the project's own file."""
    if after == before.encode("utf-8"):
        return
    changes = _settings.changed(
        _settings.read(before.encode("utf-8"), git), _settings.read(after, git)
    )
    if transfer:  # the addresses were the Hub's
        changes = {k: v for k, v in changes.items() if k.startswith("branch.")}
    if changes:
        write_config(git_dir, _settings.edited(content, changes, git))


# EOF
