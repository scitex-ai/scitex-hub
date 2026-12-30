"""Put new files into a project without losing one that is there.

:func:`place` saves a batch of files: all of them, or none. What happens to a
name that is taken is the caller's choice (:data:`ON_CONFLICT`):

* ``refuse`` (default): :class:`NamesTaken` names them, and nothing is saved.
* ``replace``: the new file takes the name.
* ``keep_both``: the new file becomes ``S01 (2).pdf``, then ``(3)``.

The name of a folder (or of a link to one) is always refused, and so is a
place inside ``.git`` and the like. Two files of one
batch with the same name are refused too, unless ``keep_both`` is chosen.

Each file is written completely in a staging folder first. Then it gets its
name with ``link``, which fails when the name exists, so two uploads at the
same moment cannot overwrite each other. Every step works on open folders that
are no links, so a folder swapped for a link meanwhile leads nowhere. A link
that has the name itself is a taken name: ``replace`` replaces the link, never
what it points at.

Names are compared as the disk compares them. ``a.txt`` and ``A.txt`` are two
files, and so are the two Unicode forms of a Japanese name; both are kept.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from django.http import JsonResponse
from django.utils.translation import gettext as _

from apps.infra.platform_app.services.paths import resolve_within

from . import keys_in_changes
from .file_changes import STAGING_PREFIX
from .filesystem.permissions import in_vcs_metadata, names_vcs_metadata

REFUSE, REPLACE, KEEP_BOTH = ON_CONFLICT = ("refuse", "replace", "keep_both")
_CHOICES = "on_conflict must be one of: " + ", ".join(ON_CONFLICT)

_NAME_BYTES = 255
_NAMED = 10
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class NamesTaken(Exception):
    """Nothing was saved: these names are taken.

    ``folders`` are those of ``names`` that belong to a folder. No
    ``on_conflict`` helps there.
    """

    def __init__(self, names: Iterable[str], folders: Iterable[str] = ()):
        self.names, self.folders = list(names), list(folders)
        super().__init__(", ".join(self.names))

    def words(self) -> str:
        """The message, written for the user."""
        if self.folders:
            return _(
                "Nothing was saved. A folder already has this name: %(names)s. "
                "Rename the file or the folder."
            ) % {"names": _named(self.folders)}
        return _(
            "Nothing was saved. A file already has this name: %(names)s. "
            "Choose whether to replace it or to keep both."
        ) % {"names": _named(self.names)}

    def as_json(self) -> JsonResponse:
        """The answer of a JSON view."""
        return JsonResponse(
            {
                "success": False,
                "code": "names_taken",
                "error": self.words(),
                "conflicts": self.names,
                "folders": self.folders,
            },
            status=409,
        )


class InvalidPlace(ValueError):
    """The path is no place for a file inside the project."""

    def as_json(self) -> JsonResponse:
        return _bad_request("Invalid path")


class NotAllowed(Exception):
    """The disk does not let the Hub write at this place. Nothing was saved."""

    def __init__(self, names: Iterable[str]):
        self.names = list(names)
        super().__init__(", ".join(self.names))

    def words(self) -> str:
        """The message, written for the user."""
        return _(
            "Nothing was saved. SciTeX Hub has no permission to write here: "
            "%(names)s. Change the permissions of the file and its folder, or "
            "choose another name."
        ) % {"names": _named(self.names)}

    def as_json(self) -> JsonResponse:
        return JsonResponse(
            {"success": False, "code": "not_allowed", "error": self.words()},
            status=403,
        )


class UnknownChoice(ValueError):
    """``on_conflict`` is none of :data:`ON_CONFLICT`."""

    def as_json(self) -> JsonResponse:
        return _bad_request(_CHOICES)


#: Everything that stops :func:`place` before a file is saved, each with
#: ``as_json()`` for a JSON view.
REFUSALS = (
    NamesTaken,
    InvalidPlace,
    NotAllowed,
    UnknownChoice,
    keys_in_changes.KeysInChange,
)


def _bad_request(message: str) -> JsonResponse:
    return JsonResponse({"success": False, "error": message}, status=400)


@dataclass(frozen=True)
class Placed:
    """One saved file: the path it was sent for, and the one it got."""

    asked: str
    path: str
    size: int
    replaced: bool

    @property
    def name(self) -> str:
        return PurePosixPath(self.path).name


def on_conflict_of(value) -> str:
    """The request's choice; none is ``refuse``. Raises :class:`UnknownChoice`."""
    value = value or REFUSE
    if value not in ON_CONFLICT:
        raise UnknownChoice(_CHOICES)
    return value


def _named(names: list[str]) -> str:
    text = ", ".join(names[:_NAMED])
    if len(names) > _NAMED:
        text += " " + _("and %(n)s more files") % {"n": len(names) - _NAMED}
    return text


# --------------------------------------------------------------------------
# places and names
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Place:
    """Where a file goes. ``folder`` has no links; ``asked`` is the caller's path."""

    asked: str
    folder: Path
    name: str

    def path(self, name: str) -> str:
        """The caller's path with another file name."""
        return self.asked[: len(self.asked) - len(self.name)] + name


def _place(root: Path, asked: str) -> _Place:
    parent, _slash, name = asked.rpartition("/")
    if (
        asked.startswith("/")
        or name in ("", ".", "..")
        or "\0" in asked
        or len(name.encode("utf-8", "surrogatepass")) > _NAME_BYTES
    ):
        raise InvalidPlace(asked)
    # "/.": the last folder keeps a space at the end of its name.
    folder = resolve_within(root, f"{parent}/.") if parent else root
    if folder is None or names_vcs_metadata(asked):
        raise InvalidPlace(asked)
    if in_vcs_metadata(root, folder.relative_to(root)):
        raise InvalidPlace(asked)
    # The nearest part that exists has to be a folder.
    there = folder
    while not os.path.lexists(there):
        there = there.parent
    if not there.is_dir():
        raise InvalidPlace(asked)
    return _Place(asked, folder, name)


def _refuse_taken(places: list[_Place], on_conflict: str) -> None:
    """Raise :class:`NamesTaken` for what can be seen before anything is written."""
    taken, folders, seen = [], [], set()
    for place in places:
        target = place.folder / place.name
        twice = target in seen
        seen.add(target)
        if target.is_dir():
            taken.append(place.asked)
            folders.append(place.asked)
        elif on_conflict != KEEP_BOTH and (
            twice or (on_conflict == REFUSE and os.path.lexists(target))
        ):
            taken.append(place.asked)
    if taken:
        raise NamesTaken(dict.fromkeys(taken), dict.fromkeys(folders))


def check_names(project_path, paths: Iterable[str]) -> None:
    """Raise :class:`NamesTaken` when a new file could not have one of *paths*."""
    root = Path(os.path.realpath(project_path))
    _refuse_taken([_place(root, path) for path in paths], REFUSE)


def numbered(name: str, number: int) -> str:
    """``S01.pdf`` -> ``S01 (2).pdf``; ``a.tar.gz`` -> ``a (2).tar.gz``."""
    stem, ending = os.path.splitext(name)
    inner, tar = os.path.splitext(stem)
    if tar.lower() == ".tar":
        stem, ending = inner, tar + ending
    mark = f" ({number})"
    while stem and len((stem + mark + ending).encode("utf-8")) > _NAME_BYTES:
        stem = stem[:-1]
    return stem + mark + ending


# --------------------------------------------------------------------------
# writing
# --------------------------------------------------------------------------


def mode_after(old: os.stat_result, new: os.stat_result) -> int:
    """The rights of the file *new* that takes the name of *old*: the old ones.

    A file from the owner's terminal can belong to another uid than the Hub's.
    The new one is the Hub's, so its old owner reaches it as the group: the
    group then gets what the owner had, or he could not edit his file any more.
    """
    mode = old.st_mode & 0o777
    if new.st_uid != old.st_uid and new.st_gid == old.st_gid:
        mode |= (mode & stat.S_IRWXU) >> 3
    return mode


class _Batch:
    """The files of one call, written to a staging folder and then named."""

    def __init__(self, root: Path):
        self.root = root
        self.root_fd = os.open(root, _FOLDER)
        self.stage = f"{STAGING_PREFIX}{uuid.uuid4().hex}"
        self.folders: list[int] = []
        self.made: list[str] = []
        self.undo: list[Callable[[], None]] = []
        try:
            os.mkdir(self.stage, 0o700, dir_fd=self.root_fd)
            self.stage_fd = os.open(self.stage, _FOLDER, dir_fd=self.root_fd)
        except BaseException:
            os.close(self.root_fd)
            raise

    def write(self, number: int, chunks: Iterable[bytes]) -> int:
        """Stage one file; its size."""
        # Below the open staging folder, wherever its path leads by now. "x" makes a
        # new file and follows no link; its rights are those of any new file, but
        # never the right for everyone to write.
        with open(f"/proc/self/fd/{self.stage_fd}/{number}", "xb") as out:
            mode = stat.S_IMODE(os.fstat(out.fileno()).st_mode)
            os.fchmod(out.fileno(), mode & ~stat.S_IWOTH)
            for chunk in chunks:
                out.write(chunk)
            return out.tell()

    def _open(self, folder: Path) -> int:
        """Open *folder*, made where it is missing, without following a link."""
        fd = os.dup(self.root_fd)
        path = ""
        try:
            for part in folder.relative_to(self.root).parts:
                path = f"{path}{part}/"
                try:
                    os.mkdir(part, dir_fd=fd)
                    self.made.append(path)
                except FileExistsError:
                    pass
                inner = os.open(part, _FOLDER, dir_fd=fd)
                os.close(fd)
                fd = inner
        except BaseException:
            os.close(fd)
            raise
        self.folders.append(fd)
        return fd

    def publish(self, number: int, place: _Place, on_conflict: str) -> tuple[str, bool]:
        """Give the staged file its name: ``(name, whether it replaced one)``."""
        staged = str(number)
        folder = self._open(place.folder)
        name, counter = place.name, 1
        while True:
            keys_in_changes.check_save(
                place.folder / name,
                self.root / self.stage / staged,
                follow_link=False,
            )
            try:
                self._name(staged, folder, name)
                return name, False
            except FileExistsError:
                if on_conflict == REFUSE:
                    raise NamesTaken([place.asked]) from None
            if on_conflict == KEEP_BOTH:
                counter += 1
                name = numbered(place.name, counter)
            elif self._replace(staged, folder, name, place.asked):
                return name, True

    def _name(self, staged: str, folder: int, name: str) -> None:
        """Fails when *name* exists, whatever it is."""
        os.link(
            staged,
            name,
            src_dir_fd=self.stage_fd,
            dst_dir_fd=folder,
            follow_symlinks=False,
        )
        ours = os.stat(staged, dir_fd=self.stage_fd)

        def back() -> None:
            there = os.stat(name, dir_fd=folder, follow_symlinks=False)
            if os.path.samestat(ours, there):
                os.unlink(name, dir_fd=folder)

        self.undo.append(back)

    def _replace(self, staged: str, folder: int, name: str, asked: str) -> bool:
        """Take the name from the file that has it; ``False`` when it is gone."""
        old = f"old-{staged}"
        try:
            there = os.stat(name, dir_fd=folder, follow_symlinks=False)
            if stat.S_ISDIR(there.st_mode):
                raise NamesTaken([asked], [asked])
            self._keep(folder, name, old)
        except FileNotFoundError:
            return False
        self.undo.append(
            lambda: os.replace(old, name, src_dir_fd=self.stage_fd, dst_dir_fd=folder)
        )
        if stat.S_ISREG(there.st_mode):
            ours = os.stat(staged, dir_fd=self.stage_fd)
            os.chmod(staged, mode_after(there, ours), dir_fd=self.stage_fd)
        os.replace(staged, name, src_dir_fd=self.stage_fd, dst_dir_fd=folder)
        return True

    def _keep(self, folder: int, name: str, old: str) -> None:
        """Keep the file that is replaced, in the staging folder, until all is saved."""
        ways = {"src_dir_fd": folder, "dst_dir_fd": self.stage_fd}
        try:
            os.link(name, old, follow_symlinks=False, **ways)
        except PermissionError:
            # The kernel lets nobody link another uid's file that he cannot
            # write (fs.protected_hardlinks), such as one from the owner's
            # terminal. Moving it needs rights on the folder only.
            os.rename(name, old, **ways)

    def take_back(self) -> None:
        """Undo what was named, newest first, and the folders made for it."""
        for step in reversed(self.undo):
            try:
                step()
            except FileNotFoundError:
                pass  # gone meanwhile: nothing to undo
        for path in reversed(self.made):
            try:
                os.rmdir(path, dir_fd=self.root_fd)
            except OSError:
                pass  # somebody else uses it already

    def close(self) -> None:
        for name in os.listdir(self.stage_fd):
            os.unlink(name, dir_fd=self.stage_fd)
        os.rmdir(self.stage, dir_fd=self.root_fd)
        for fd in (*self.folders, self.stage_fd, self.root_fd):
            os.close(fd)


def place(
    project_path,
    files: Iterable[tuple[str, Iterable[bytes]]],
    on_conflict: str = REFUSE,
) -> list[Placed]:
    """Save *files*, ``(path in the project, its bytes in pieces)``: all or none.

    Raises one of :data:`REFUSALS`, and then nothing was saved.
    """
    root = Path(os.path.realpath(project_path))
    files = list(files)
    places = [_place(root, path) for path, _chunks in files]
    _refuse_taken(places, on_conflict)
    try:
        batch = _Batch(root)
    except PermissionError:
        raise NotAllowed([where.asked for where in places]) from None
    placed = []
    try:
        sizes = [batch.write(i, chunks) for i, (_path, chunks) in enumerate(files)]
        for number, (where, size) in enumerate(zip(places, sizes)):
            try:
                name, replaced = batch.publish(number, where, on_conflict)
            except PermissionError:
                raise NotAllowed([where.asked]) from None
            placed.append(Placed(where.asked, where.path(name), size, replaced))
    except NamesTaken:
        # Taken since the look above: look again, to name all of them.
        batch.take_back()
        _refuse_taken(places, on_conflict)
        raise
    except BaseException:
        batch.take_back()
        raise
    finally:
        batch.close()
    return placed


# --------------------------------------------------------------------------
# moving and copying to a name that has to be free
# --------------------------------------------------------------------------


def _entry(root, path) -> str:
    """*path* as an entry of a folder inside *root*, or :class:`InvalidPlace`.

    Links on the way are followed, one at the entry itself is not.
    """
    root = os.path.realpath(root)
    folder, name = os.path.split(os.fspath(path))
    if name in ("", ".", ".."):
        raise InvalidPlace(path)
    entry = os.path.normpath(os.path.join(os.path.realpath(folder), name))
    if not entry.startswith(root + os.sep):
        raise InvalidPlace(path)
    return entry


def copy_new(root, source, target) -> None:
    """Copy a file inside *root*. ``FileExistsError`` when *target* exists."""
    source, target = _entry(root, source), _entry(root, target)
    with open(source, "rb") as original, open(target, "xb") as copy:
        shutil.copyfileobj(original, copy)
    shutil.copystat(source, target)


def move_new(root, source, target) -> None:
    """Move an entry inside *root*. ``FileExistsError`` when *target* exists."""
    source, target = _entry(root, source), _entry(root, target)
    if os.path.lexists(target):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target)
    if os.path.isdir(source) and not os.path.islink(source):
        # A rename never replaces a file, or a folder that holds something.
        shutil.move(source, target)
        return
    try:
        os.link(source, target, follow_symlinks=False)
    except OSError as problem:
        if problem.errno != errno.EXDEV or os.path.islink(source):
            raise
        copy_new(root, source, target)
    os.unlink(source)


__all__ = [
    "KEEP_BOTH",
    "ON_CONFLICT",
    "REFUSALS",
    "REFUSE",
    "REPLACE",
    "InvalidPlace",
    "NamesTaken",
    "NotAllowed",
    "Placed",
    "UnknownChoice",
    "check_names",
    "copy_new",
    "move_new",
    "numbered",
    "on_conflict_of",
    "place",
]


# EOF
