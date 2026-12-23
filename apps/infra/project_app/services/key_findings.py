"""Keys found in a project: where, of which kind, and what its owner said.

One vocabulary for every check: before a project becomes public
(``publish_check``), and when a push, a save or a commit brings something in
(``keys_in_changes``). The finder is ``scitex_security.secrets_in_text``; it
runs on this machine. No function here returns, stores or logs a key's value.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from scitex_security.secrets_in_text import MAX_FILE_BYTES, find_secrets

from ..models import KeyFinding

#: This many places are named in one message; the project's page names them all.
NAMED = 5
#: This many places are remembered from one check.
_REMEMBERED = 1000
#: A private key is told apart from another by this many lines at most.
_KEY_LINES = 200


@dataclass(frozen=True)
class Found:
    """One key: its kind and where it stands. There is no field for its value."""

    kind: str
    path: str
    line: int
    place: str


def printable(path: str) -> str:
    """A file name to show or to store: it may hold any character on disk."""
    return "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}" for c in path)


def place_of(path: str, lines: list[str], line: int) -> str:
    """The hash of the text at *line* (from 1) in the file *path*.

    A private key's first line is the same in every key, so its whole block
    counts. What stands there has at least the strength of a key, so the hash
    does not give it away.
    """
    block = [lines[line - 1].strip()]
    if "PRIVATE KEY" in block[0] and "-----END" not in block[0]:
        for following in lines[line : line + _KEY_LINES]:
            block.append(following.strip())
            if "-----END" in following:
                break
    text = "\0".join([path, *block])
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def find_in_text(text: str, path: str) -> list[Found]:
    """The keys in one text, each place once."""
    secrets = find_secrets(text, path)
    if not secrets:
        return []
    lines = text.split("\n")
    path = printable(path)
    found = {}
    for secret in secrets:
        place = place_of(path, lines, secret.line)
        found.setdefault(place, Found(secret.kind, path, secret.line, place))
    return list(found.values())


def find_in_bytes(data: bytes, path: str) -> list[Found]:
    """The keys in a file's content; binary and very large ones hold data."""
    if len(data) > MAX_FILE_BYTES or b"\x00" in data[:8192]:
        return []
    return find_in_text(data.decode("utf-8", "replace"), path)


def without_answered(project, found: Iterable[Found]) -> list[Found]:
    """*found*, each place once, without those the owner called not a real key."""
    once: dict[str, Found] = {}
    for f in found:
        once.setdefault(f.place, f)
    if not once:
        return []
    answered = set(
        KeyFinding.objects.filter(
            project_id=project.pk, not_real_at__isnull=False
        ).values_list("place", flat=True)
    )
    return [f for f in once.values() if f.place not in answered]


def remember(project, found: Iterable[Found], *, saved: bool) -> None:
    """Keep the places of *found*: for the owner's answer, and for one mail.

    ``saved``: the change is in the project; False: it was stopped.
    """
    found = list(found)[:_REMEMBERED]
    if not found:
        return
    KeyFinding.objects.bulk_create(
        [
            KeyFinding(
                project_id=project.pk,
                place=f.place,
                path=f.path,
                line=f.line,
                kind=f.kind,
                saved=saved,
            )
            for f in found
        ],
        ignore_conflicts=True,
    )
    if saved:
        KeyFinding.objects.filter(
            project_id=project.pk, place__in=[f.place for f in found], saved=False
        ).update(saved=True)


def open_findings(project):
    """The places the owner has not answered."""
    return KeyFinding.objects.filter(project_id=project.pk, not_real_at__isnull=True)


def may_answer(user, project) -> bool:
    """Whoever may make the project public may say that a key is not a real one."""
    return bool(user.is_authenticated) and project.owner_id == user.pk


def not_real(project, user, ids: Iterable) -> int:
    """Remember that the keys at these places are not real ones; how many."""
    if not may_answer(user, project):
        raise PermissionError("only the owner of the project may answer")
    ids = [int(i) for i in ids if str(i).isdecimal()]
    return (
        open_findings(project)
        .filter(pk__in=ids)
        .update(not_real_at=timezone.now(), not_real_by=user)
    )


def page_url(project) -> str:
    """The project's page about keys, as a link for a mail or a terminal."""
    path = reverse(
        "project_app:keys",
        kwargs={"username": project.owner.username, "slug": project.slug},
    )
    return settings.SITE_URL.rstrip("/") + path


def places(found: list) -> str:
    """The places in words: kind, file and line."""
    named = [
        _("%(kind)s in %(path)s, line %(line)s")
        % {"kind": f.kind, "path": f.path, "line": f.line}
        for f in found[:NAMED]
    ]
    if len(found) > NAMED:
        named.append(_("and %(n)s more") % {"n": len(found) - NAMED})
    return "; ".join(named)


def answer_hint(project) -> str:
    return _("Not a real key? The owner of the project can say so here: %(url)s") % {
        "url": page_url(project)
    }


class KeysFound(ValidationError):
    """Something was not done because of keys. ``found`` says where."""

    def __init__(self, message: str, found: list[Found], code: str):
        self.found = found
        super().__init__(message, code=code)

    def __str__(self) -> str:
        return " ".join(self.messages)


# EOF
