"""Git in a project's folder: the one door for every call of the Hub.

Git runs with the settings of the Hub, not with those of the project
(``_repository.py`` tells how). Use :func:`run` where ``subprocess.run`` would run
``git``; it takes the same arguments and answers in the same way. A folder without
a repository of its own, and one the Hub does not open, answer like a failed Git
(return code 128 and a line in ``stderr``), so a page that shows a project without
a history shows this one too.

A transfer (``push``, ``pull``, ``fetch``) goes to the project's own repository on
our Git server and nowhere else. The address is the Hub's, not the one in the
project's file. The credential goes along with these calls only.

``tests/develop/test_one_door_to_git.py`` refuses a call that goes past this.
"""

from __future__ import annotations

import base64
import contextlib
import logging
import subprocess
from pathlib import Path
from typing import Iterator, Mapping, Optional
from urllib.parse import urlsplit

from . import _repository, _settings
from ._words import (
    ELSEWHERE,
    NO_REPOSITORY,
    REFUSED,
    RepositoryRefused,
    one_line,
)

logger = logging.getLogger(__name__)


def server() -> str:
    """The address of our Git server, as this process reaches it."""
    from django.conf import settings

    return (getattr(settings, "GITEA_URL", "") or "").rstrip("/")


def _our_hosts(project) -> set[str]:
    from django.conf import settings

    ours = (
        server(),
        getattr(settings, "SCITEX_HUB_GITEA_URL", "") or "",
        getattr(project, "gitea_clone_url", "") or "",
    )
    hosts = {urlsplit(address).hostname for address in ours}
    hosts.add(getattr(settings, "SCITEX_HUB_GIT_DOMAIN", None))
    return {host for host in hosts if host} | {"gitea"}


def address_of(project) -> str:
    """The project's repository on our Git server; "" without a server.

    Under the person's name, also for a project of an organisation: that is where
    ``signals.gitea_repository`` makes it. Raises :class:`RepositoryRefused` for a
    person without a recorded account there: the name may be somebody else's.
    """
    from apps.infra.gitea_app.services.own_account import recorded_id

    if not server():
        return ""
    if recorded_id(project.owner) is None:
        raise RepositoryRefused("account", "its owner has no recorded Git account")
    name = getattr(project, "gitea_repo_name", "") or project.slug
    return f"{server()}/{project.owner.username}/{name}.git"


def _host(address: str) -> str:
    if "://" in address:
        return (urlsplit(address).hostname or "").lower()
    return address.partition(":")[0].rpartition("@")[2].lower()  # git@host:path


def _login(address: str) -> Optional[tuple[str, str]]:
    """The credential for exactly this repository, or None without a token."""
    from django.conf import settings

    token = getattr(settings, "GITEA_TOKEN", "")
    if not token or not address.startswith(("http://", "https://")):
        return None
    basic = base64.b64encode(f"{token}:".encode()).decode()
    return f"http.{address}.extraHeader", f"Authorization: Basic {basic}"


def _own_address(folder: Path) -> str:
    """Where the project in *folder* may send its ``origin``; raises if nowhere."""
    from ..keys_in_changes import project_at

    at = project_at(folder / "file")
    if at is None:
        raise RepositoryRefused("address", "the folder is no project's")
    with _repository.git_folder(folder) as git_dir:
        content = _repository.read_config(git_dir)
    settings = dict(_settings.of_the_project(content, _repository.real_git()))
    origin = settings.get("remote.origin.url", "")
    if not origin:
        raise RepositoryRefused("origin", "the project has no origin")
    ours = server() and origin.startswith(f"{server()}/")
    if not ours and _host(origin) not in _our_hosts(at[0]):
        raise RepositoryRefused("address", "its origin is on another server")
    return address_of(at[0])


@contextlib.contextmanager
def _call(argv, cwd, env, to) -> Iterator[tuple[list[str], dict]]:
    argv = list(argv)
    if argv and str(argv[0]) == "git":
        argv = argv[1:]
    addresses, login = None, None
    if _repository.command_of([str(a) for a in argv]) in _repository.TRANSFERS:
        if any("://" in str(a) or "::" in str(a) for a in argv):
            raise RepositoryRefused("address", "an address instead of a name")
        addresses = dict(to) if to else {"origin": _own_address(Path(cwd))}
        login = _login(next(iter(addresses.values())))
    with _repository.prepared(
        argv, cwd, addresses=addresses, login=login, env=env
    ) as ready:
        yield ready


def run(
    argv,
    *,
    cwd,
    env: Optional[Mapping[str, str]] = None,
    to: Optional[Mapping[str, str]] = None,
    check: bool = False,
    **popen,
) -> subprocess.CompletedProcess:
    """``subprocess.run(["git", ...], cwd=...)`` for a project's folder.

    ``env``: only who makes a commit is taken from it (:func:`git_identity_env`).
    ``to``: ``{remote name: address}`` for a transfer to another repository that
    the *Hub* has chosen. Never put a value there that a user has written.
    """
    try:
        with _call(argv, cwd, env, to) as (ready, options):
            done = subprocess.run(ready, **options, **popen)
    except RepositoryRefused as refused:
        if refused.kind not in ("none", "origin"):
            logger.warning(
                "git not run in %s: %s", one_line(cwd), one_line(refused.detail)
            )
        done = _refused(argv, refused, popen)
    if check:
        done.check_returncode()
    return done


def _refused(argv, refused: RepositoryRefused, popen) -> subprocess.CompletedProcess:
    text = any(
        popen.get(name) for name in ("text", "universal_newlines", "encoding", "errors")
    )
    words = refused.stderr() + "\n"
    out, err = ("", words) if text else (b"", words.encode())
    piped = popen.get("capture_output")
    return subprocess.CompletedProcess(
        list(argv),
        128,
        out if piped or popen.get("stdout") == subprocess.PIPE else None,
        err if piped or popen.get("stderr") == subprocess.PIPE else None,
    )


@contextlib.contextmanager
def started(argv, *, cwd, **popen) -> Iterator[subprocess.Popen]:
    """A running ``git`` to talk to, e.g. ``cat-file --batch``. Raises
    :class:`RepositoryRefused` where :func:`run` would answer with 128."""
    with _call(argv, cwd, None, None) as (ready, options):
        process = subprocess.Popen(ready, **options, **popen)
        try:
            yield process
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()


__all__ = [
    "ELSEWHERE",
    "NO_REPOSITORY",
    "REFUSED",
    "RepositoryRefused",
    "address_of",
    "run",
    "server",
    "started",
]

# EOF
