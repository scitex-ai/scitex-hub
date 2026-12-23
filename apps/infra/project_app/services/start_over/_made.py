"""What the apps made in a project: found on disk, and what of it has to stay.

An app declares it beside its operations (``scitex_sdk.made.Made``);
:func:`app_made` collects the declarations of every app this Hub admits, as
``grades.app_places`` does for the places. An app or an SDK that knows no
``made`` declares nothing, so nothing of it is ever taken.

:func:`find` looks, in one open project folder, for what the declarations name:

* A ``*`` is one name that does not begin with a dot, as in a shell: there
  the apps keep locks and unfinished work. Links are not followed: a declared path that leads
  through one stays, and a link lying at a declared path is that link itself.
* An app may say why one thing has to stay (``keep``). If it cannot say it, the
  thing stays.
* Whatever an app declared, the grades file, the project's identities, a
  source's own record and nested Git repositories stay (:func:`must_stay`). A
  record directly in a made thing is that thing's own and goes with it.
"""

from __future__ import annotations

import logging
import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from django.utils.translation import gettext as _

from ..grades import GRADES_FILE, SOURCE_RECORD
from ..project_reset import PRESERVED_PATHS
from ..safe_move import is_folder, look, may, not_ours_to_empty, open_folder

logger = logging.getLogger(__name__)

_ALWAYS_STAY = frozenset({GRADES_FILE, *PRESERVED_PATHS})


@dataclass(frozen=True)
class Thing:
    """One made file or folder. ``label`` is untranslated, "" when it has none;
    ``reason`` says why it stays, "" when it may go."""

    path: str
    label: str
    edited: bool = False
    published: bool = False
    reason: str = ""


def and_above(path: str) -> list[str]:
    """*path* and every folder it lies in."""
    names = path.split("/")
    return ["/".join(names[: end + 1]) for end in range(len(names))]


def made_of(plugins) -> tuple:
    """What *plugins* declare; nothing for one built without ``made``."""
    return tuple(made for plugin in plugins for made in getattr(plugin, "made", ()))


@lru_cache(maxsize=1)
def app_made() -> tuple:
    """What every app this Hub admits declares (fixed until a restart)."""
    from scitex_sdk.app.api_serve import admitted_plugins

    return made_of(plugin for _ref, plugin in admitted_plugins())


def find(root: Path, folder: int, declared) -> list[Thing]:
    """The declared things there are in the project, by path.

    *folder* is the open folder of the project at *root*.
    """
    found: dict[str, Thing] = {}
    for made in declared:
        for path, reason in _matches(folder, made.path.split("/")):
            thing = Thing(
                path,
                made.label,
                made.edited,
                made.published,
                reason or _asked(made.keep, root, path),
            )
            other = found.get(path)
            if other is not None:  # two declarations: the more careful of both
                thing = replace(
                    other,
                    edited=other.edited or thing.edited,
                    published=other.published or thing.published,
                    reason=other.reason or thing.reason,
                )
            found[path] = thing
    return [found[path] for path in sorted(found)]


def _asked(keep, root: Path, path: str) -> str:
    """The app's reason why *path* stays, "" when it may go."""
    if keep is None:
        return ""
    try:
        reason = keep(root, path)
    except Exception:  # noqa: BLE001 - whatever an app raises, the thing stays
        logger.exception("the app could not say whether %s may go", path)
        return _("The app could not tell whether this may go.")
    if reason is None:
        return ""
    return str(reason).strip() or _("The app wants to keep this.")


def _matches(folder: int, names: list[str], above: str = "") -> Iterator[tuple]:
    """``(path, why it stays)`` for everything the declared *names* lead to."""
    head, rest = names[0], names[1:]
    shown = (name for name in os.listdir(folder) if not name.startswith("."))
    for name in sorted(shown) if head == "*" else [head]:
        found = look(folder, name)
        if found is None or name.casefold() == ".git":
            continue
        path = above + name
        if not rest:
            yield path, ""
        elif stat.S_ISLNK(found.st_mode):
            if head != "*":
                yield "/".join([path, *rest]), _("It is reached through a link.")
        elif stat.S_ISDIR(found.st_mode):
            if not may(folder, name, os.R_OK | os.X_OK):
                yield path, _unreadable()
                continue
            with open_folder(folder, [name]) as below:
                if _is_repository(below):
                    yield path, _repository()
                else:
                    yield from _matches(below, rest, path + "/")


def must_stay(folder: int, path: str, things: set[str]) -> dict[str, str]:
    """``{path: why}`` of what stays inside the thing at *path*, or is it.

    *things* are the paths of all made things: a record directly in one of them
    says how confidential that thing is, so it goes and comes back with it.
    """
    *parents, name = path.split("/")
    with open_folder(folder, parents) as parent:
        return dict(_staying(parent, name, path, things))


def leaves_something(folder: int, path: str, inside: dict[str, str]) -> bool:
    """Whether the thing at *path* holds more than what stays (*inside*)."""
    if path in inside:
        return False
    if not any(stay.startswith(path + "/") for stay in inside):
        return True
    with open_folder(folder, path.split("/")) as opened:
        names = os.listdir(opened)
    return any(leaves_something(folder, f"{path}/{name}", inside) for name in names)


def _staying(
    parent: int, name: str, path: str, things: set[str]
) -> Iterator[tuple[str, str]]:
    info = look(parent, name)
    if info is None:
        return
    if path in _ALWAYS_STAY:
        yield path, _("It belongs to the project itself.")
    elif name == SOURCE_RECORD:
        if path.rpartition("/")[0] not in things or path in things:
            yield path, _("It is the record of a source.")
    elif stat.S_ISDIR(info.st_mode):
        if not may(parent, name, os.R_OK | os.X_OK):
            yield path, _unreadable()
            return
        with open_folder(parent, [name]) as folder:
            if _is_repository(folder):
                yield path, _repository()
                return
            for child in sorted(os.listdir(folder)):
                yield from _staying(folder, child, f"{path}/{child}", things)


def closed_folder(folder: int, path: str, staying: set[str]) -> str | None:
    """The first folder that has to change for *path* to go, and may not be changed.

    "" is the project's own folder. The system lets nobody move a folder that
    is write-protected, or take something out of one. A protected folder deeper
    inside goes along, unless it is somebody else's: the Hub could not delete it
    after the time it is kept.
    """
    *parents, name = path.split("/")
    with open_folder(folder, parents) as parent:
        if not may(parent, ".", os.W_OK | os.X_OK):
            return "/".join(parents)
        if not is_folder(parent, name):
            return None
        if not may(parent, name, os.W_OK | os.X_OK):
            return path
        return _closed_inside(parent, name, path, staying)


def _closed_inside(parent: int, name: str, path: str, staying: set[str]) -> str | None:
    in_part = any(stay.startswith(path + "/") for stay in staying)
    if not_ours_to_empty(parent, name) or (
        in_part and not may(parent, name, os.W_OK | os.X_OK)
    ):
        return path
    with open_folder(parent, [name]) as inside:
        for child in sorted(os.listdir(inside)):
            below = f"{path}/{child}"
            if below in staying or not is_folder(inside, child):
                continue
            closed = _closed_inside(inside, child, below, staying)
            if closed is not None:
                return closed
    return None


def _unreadable() -> str:
    return _("It cannot be read.")


def _repository() -> str:
    return _("It is a Git repository of its own.")


def _is_repository(folder: int) -> bool:
    """A work tree with its own ``.git``, or a bare repository."""
    if look(folder, ".git") is not None:
        return True
    return all(look(folder, name) for name in ("HEAD", "objects", "refs"))


# EOF
