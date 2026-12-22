"""Before a project becomes public: does it hold a key or a token?

Operator, 2026-12-23 (uid 3685): do as GitHub and Hugging Face do. GitHub stops
a push with a key into a public repository, and lets its owner say that the key
is not a real one. Here the step to "public" is stopped the same way, for the
files as they are and for every earlier version, which visitors can read too.

``Project.save`` calls :func:`check_before_public`, so no page, API or command
can go around it. The finder is ``scitex_security.secrets_in_text``; it runs on
this machine, and neither the message nor the log ever holds a key's value.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from scitex_security.secrets_in_text import (
    MAX_FILE_BYTES,
    Secret,
    find_secrets,
    find_secrets_in_files,
)

logger = logging.getLogger(__name__)

#: A project that takes longer to read is not published unread.
SECONDS = 90
#: This many places are named in the message.
_NAMED = 5


class KeysInProject(ValidationError):
    """The project holds keys, so it was not made public."""

    def __init__(self, found: list[Secret]):
        self.found = found
        places = [
            _("%(kind)s in %(path)s, line %(line)s")
            % {"kind": s.kind, "path": s.path, "line": s.line}
            for s in found[:_NAMED]
        ]
        if len(found) > _NAMED:
            places.append(_("and %(n)s more") % {"n": len(found) - _NAMED})
        super().__init__(
            _(
                "Not made public: the project holds keys that everyone could "
                "read: %(places)s. Make a new key at the service, then remove "
                "the old one here, from earlier versions too."
            )
            % {"places": "; ".join(places)},
            code="keys_in_project",
        )


class NotChecked(ValidationError):
    """The project could not be read to its end, so it was not made public."""

    def __init__(self):
        super().__init__(
            _("Not made public: the project could not be checked for keys. Try again."),
            code="not_checked",
        )


def _files(root: Path):
    for folder, names, files in os.walk(root, followlinks=False):
        if ".git" in names:
            names.remove(".git")
        for name in files:
            yield os.path.relpath(os.path.join(folder, name), root)


def _git(root: Path, *args, **kwargs):
    return subprocess.Popen(
        ["git", "-C", str(root), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        **kwargs,
    )


def _earlier_versions(root: Path, until: float):
    """The keys in every file version that a branch or tag still reaches."""
    listed = subprocess.run(
        ["git", "-C", str(root), "rev-list", "--objects", "--all"],
        capture_output=True,
        timeout=max(1, until - time.monotonic()),
    )
    if listed.returncode:
        raise NotChecked
    names = {}
    for line in listed.stdout.splitlines():
        sha, _space, name = line.partition(b" ")
        if name:
            names.setdefault(sha, name.decode("utf-8", "replace"))
    if not names:
        return
    sizes = subprocess.run(
        ["git", "-C", str(root), "cat-file", "--batch-check"],
        input=b"\n".join(names) + b"\n",
        capture_output=True,
        timeout=max(1, until - time.monotonic()),
    ).stdout.splitlines()
    wanted = [
        parts[0]
        for parts in (line.split() for line in sizes)
        if len(parts) == 3 and parts[1] == b"blob" and int(parts[2]) <= MAX_FILE_BYTES
    ]
    reader = _git(root, "cat-file", "--batch", stdin=subprocess.PIPE)
    try:
        for sha in wanted:
            if time.monotonic() > until:
                raise NotChecked
            reader.stdin.write(sha + b"\n")
            reader.stdin.flush()
            head = reader.stdout.readline().split()
            if len(head) != 3:
                raise NotChecked
            data = reader.stdout.read(int(head[2]))
            reader.stdout.read(1)
            if b"\x00" not in data[:8192]:
                yield from find_secrets(data.decode("utf-8", "replace"), names[sha])
    finally:
        reader.stdin.close()
        reader.stdout.close()
        reader.wait()


def keys_in(root: Path) -> list[Secret]:
    """The keys in the project's files and in their earlier versions, each place once."""
    until = time.monotonic() + SECONDS
    found = []
    for secret in find_secrets_in_files(root, _files(root)):
        found.append(secret)
        if time.monotonic() > until:
            raise NotChecked
    if (root / ".git").exists():
        try:
            found.extend(_earlier_versions(root, until))
        except subprocess.TimeoutExpired:
            raise NotChecked from None
    return list(dict.fromkeys(found))


def check_before_public(project) -> None:
    """Raise when *project* holds keys, or cannot be read. Without files: fine."""
    root = project.get_local_path()
    if not root or not Path(root).is_dir():
        return
    found = keys_in(Path(root))
    if found:
        logger.warning(
            "project %s was not made public: %s",
            project.pk,
            sorted({secret.kind for secret in found}),
        )
        raise KeysInProject(found)


# EOF
