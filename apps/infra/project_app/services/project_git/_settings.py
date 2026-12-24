"""The settings Git runs with in a project: the Hub's own, and a few of the project's.

Git never reads a project's ``.git/config`` itself. The Hub reads it as data, takes
the values listed here, and hands Git a file of its own. Everything else in the
project's file has no effect in the Hub. It still works in the project's terminal.

Standard library only: ``git_program.py`` uses it outside Django.
"""

from __future__ import annotations

import functools
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Mapping, Optional

from ._words import RepositoryRefused

#: What of a project's settings has an effect in the Hub. ``*`` is a free name.
ALLOWED = frozenset(
    {
        "branch.*.merge",
        "branch.*.remote",
        "core.abbrev",
        "core.autocrlf",
        "core.eol",
        "core.filemode",
        "core.ignorecase",
        "core.precomposeunicode",
        "core.quotepath",
        "core.safecrlf",
        "core.sparsecheckout",
        "core.sparsecheckoutcone",
        "core.symlinks",
        "extensions.objectformat",
        "init.defaultbranch",
        "pull.ff",
        "pull.rebase",
        "push.default",
        "remote.*.fetch",
        "remote.*.url",
        "user.email",
        "user.name",
    }
)
_ONE_OF = {
    "pull.rebase": {"true", "false", "merges"},
    "extensions.objectformat": {"sha1", "sha256"},
}
#: Extensions that change nothing for the Hub. Another one is a format it cannot read.
_HARMLESS_EXTENSIONS = {
    "extensions.objectformat",
    "extensions.worktreeconfig",
    "extensions.partialclone",
    "extensions.noop",
}
LARGEST = 1 << 20

#: Git keeps these two in ``.git/config.worktree``, and only with that extension.
#: The Writer's workspace is a sparse checkout: without them its files look
#: deleted.
_WORKTREE = "extensions.worktreeconfig"
_SPARSE = frozenset({"core.sparsecheckout", "core.sparsecheckoutcone"})

#: The Hub's own. They come last, and nothing of the project follows them.
OURS = (
    ("core.bare", "false"),
    ("core.logallrefupdates", "true"),
    ("core.fsmonitor", "false"),
    ("core.pager", "cat"),
    ("core.editor", "false"),
    ("core.sshcommand", "false"),
    ("credential.helper", ""),
    ("commit.gpgsign", "false"),
    ("tag.gpgsign", "false"),
    ("gc.auto", "0"),
    ("maintenance.auto", "false"),
    ("submodule.recurse", "false"),
    ("fetch.recursesubmodules", "false"),
    ("push.recursesubmodules", "no"),
    ("diff.ignoresubmodules", "all"),
    ("safe.barerepository", "explicit"),
    ("http.followredirects", "false"),
    ("protocol.allow", "never"),
)

Settings = tuple[tuple[str, str], ...]


def shape(key: str) -> str:
    """``remote.origin.url`` as ``remote.*.url``: the name in the middle is free."""
    first, _, rest = key.partition(".")
    middle, dot, last = rest.rpartition(".")
    return f"{first}.*.{last}" if dot else key


@functools.lru_cache(maxsize=512)
def read(content: bytes, git: str) -> Settings:
    """Every ``(key, value)`` of a config file, without what it includes."""
    if len(content) > LARGEST:
        raise RepositoryRefused("settings", "the settings file is too large")
    with tempfile.NamedTemporaryFile(prefix="hub-git-") as copy:
        copy.write(content)
        copy.flush()
        done = subprocess.run(
            [git, "config", "--file", copy.name, "--no-includes", "--list", "-z"],
            capture_output=True,
            env=PLAIN_ENVIRONMENT,
            cwd="/",
            timeout=10,
        )
    if done.returncode:
        raise RepositoryRefused("settings", "the settings file is not readable")
    pairs = []
    for item in done.stdout.decode("utf-8", "replace").split("\0"):
        if item:
            key, given, value = item.partition("\n")
            pairs.append((key, value if given else "true"))
    return tuple(pairs)


def of_the_project(content: bytes, git: str) -> Settings:
    """The allowed part of a project's settings."""
    kept = []
    for key, value in read(content, git):
        if key.startswith("extensions.") and key not in _HARMLESS_EXTENSIONS:
            if not (key == "extensions.refstorage" and value == "files"):
                raise RepositoryRefused("format", f"unknown extension {key}")
        kind = shape(key)
        if kind not in ALLOWED or value not in _ONE_OF.get(kind, {value}):
            continue
        if any(ord(sign) < 32 or ord(sign) == 127 for sign in key + value):
            continue
        kept.append((key, value))
    return tuple(kept)


def of_the_work_tree(content: bytes, more, git: str) -> Settings:
    """The sparse checkout's settings; ``more()`` reads ``config.worktree``."""
    if dict(read(content, git)).get(_WORKTREE) != "true":
        return ()
    return tuple(entry for entry in read(more(), git) if entry[0] in _SPARSE)


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def written(settings) -> str:
    """The text of a config file with these settings, in this order."""
    lines = []
    for key, value in settings:
        section, _, rest = key.partition(".")
        middle, dot, name = rest.rpartition(".")
        head = f"[{section} {_quoted(middle)}]" if dot else f"[{section}]"
        lines.append(f"{head}\n\t{name} = {_quoted(value)}\n")
    return "".join(lines)


def for_git(project: Settings, hooks: str, more: Settings = ()) -> str:
    """The whole file Git gets: the project's part, then the Hub's."""
    version = "1" if any(k == "extensions.objectformat" for k, _ in project) else "0"
    fixed = (("core.repositoryformatversion", version), ("core.hookspath", hooks))
    return written((*project, *OURS, *fixed, *more))


def transports(addresses) -> Settings:
    """The one way to each address; every other way stays closed."""
    schemes = {a.partition("://")[0] if "://" in a else "file" for a in addresses}
    return tuple((f"protocol.{s}.allow", "always") for s in sorted(schemes))


def with_login(login: tuple[str, str]) -> dict[str, str]:
    """A setting handed over in the environment: other users can read ``argv``."""
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": login[0],
        "GIT_CONFIG_VALUE_0": login[1],
    }


def changed(before: Settings, after: Settings) -> dict[str, list[str]]:
    """Allowed keys that a command (``remote add``, ``push -u``) has changed."""

    def grouped(settings):
        out: dict[str, list[str]] = {}
        for key, value in settings:
            if shape(key) in ALLOWED:
                out.setdefault(key, []).append(value)
        return out

    old, new = grouped(before), grouped(after)
    return {
        key: new.get(key, [])
        for key in {*old, *new}
        if old.get(key, []) != new.get(key, [])
    }


def edited(content: bytes, changes: Mapping[str, list[str]], git: str) -> bytes:
    """A project's config file with *changes* made and the rest left as it is."""
    with tempfile.TemporaryDirectory(prefix="hub-git-") as folder:
        copy = Path(folder) / "config"
        copy.write_bytes(content)

        def config(*args: str, fine=(0,)) -> None:
            done = subprocess.run(
                [git, "config", "--file", str(copy), *args],
                capture_output=True,
                env=PLAIN_ENVIRONMENT,
                cwd="/",
                timeout=10,
            )
            if done.returncode not in fine:
                raise RepositoryRefused("settings", "the settings cannot be changed")

        for key, values in sorted(changes.items()):
            config("--unset-all", key, fine=(0, 5))
            for value in values:
                config("--add", key, value)
        return copy.read_bytes()


#: All a Git process inherits. The server's own environment stays with the server.
PLAIN_ENVIRONMENT = {
    "PATH": "/usr/bin:/bin",
    "HOME": "/nonexistent",
    "LC_ALL": "C.UTF-8",
    "LANGUAGE": "",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_ATTR_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ASKPASS": "false",
    "SSH_ASKPASS": "false",
    "GIT_SSH_COMMAND": "false",
    "GIT_EDITOR": "false",
    "GIT_SEQUENCE_EDITOR": "false",
    "GIT_PAGER": "cat",
    "GIT_PROTOCOL_FROM_USER": "0",
}
_FROM_CALLER = re.compile(r"GIT_(AUTHOR|COMMITTER)_(NAME|EMAIL|DATE)")


def from_caller(env: Optional[Mapping[str, str]]) -> dict[str, str]:
    """What a caller may add to the environment: who makes a commit."""
    return {k: v for k, v in (env or {}).items() if _FROM_CALLER.fullmatch(k)}


# EOF
