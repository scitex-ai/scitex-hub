"""What "Start over" took: kept outside the project, brought back, deleted.

One run is one folder, ``<project_work.folder_of(project)>/<id>``: ``files``
holds the things at their paths in the project, ``record.json`` says when, by
whom, what, and whether each thing goes whole or in part. The record is written
before the first file moves, so a run that was cut off is listed like any other
and can be brought back.

What a declaration matched is one thing: it comes back whole, to its place or
beside what is there now, and is never mixed with it (an old version of an
article into a new one). Only the folders above the things are merged, and a
thing that went in part because something in it had to stay.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from django.utils.translation import gettext as _

from .. import grades, project_work
from ..safe_move import drop_leftover, is_folder, look, move, open_folder
from ._made import Thing, and_above

logger = logging.getLogger(__name__)

KEPT_DAYS = 30
#: The most files put beside newer ones that an answer names.
_NAMED = 50
_RECORD = "record.json"
_ID = re.compile(r"\d{8}t\d{6}z-[0-9a-f]{8}")
_STAMP = "%Y%m%dt%H%M%Sz"


class NotKept(LookupError):
    """Nothing is kept under this id."""


class FolderClosed(Exception):
    """A folder of the project may not be changed by the Hub; the text names it."""

    def __init__(self, path: str, *, some_back: bool = False):
        name = path or _("the project's own folder")
        if some_back:
            text = _(
                "The folder “%(name)s” is write-protected, so not everything could "
                "be brought back. The rest is still kept. Allow changes to this "
                "folder and bring it back again."
            )
        else:
            text = _(
                "The folder “%(name)s” is write-protected, so nothing was taken "
                "away. Allow changes to this folder, or leave it out, and try again."
            )
        super().__init__(text % {"name": name})


def new_run(
    project, user, things: list[Thing], staying=frozenset()
) -> tuple[Path, dict]:
    """A folder for *things*, whose record is written; *staying* does not go."""
    now = datetime.now(timezone.utc)
    run = project_work.folder_of(project.pk) / (
        f"{now.strftime(_STAMP)}-{uuid.uuid4().hex[:8]}"
    )
    run.mkdir(mode=0o700)
    (run / "files").mkdir(mode=0o700)
    record = {
        "at": now.isoformat(timespec="seconds"),
        "by": user.username,
        "things": [
            {
                "path": t.path,
                "label": t.label,
                "whole": not any(s.startswith(t.path + "/") for s in staying),
            }
            for t in things
        ],
        "commit": "",
    }
    write_record(run, record)
    return run, record


def write_record(run: Path, record: dict) -> None:
    draft = run / f"{_RECORD}.new"
    draft.write_text(json.dumps(record))
    draft.replace(run / _RECORD)


def summary(run: Path, record: dict) -> dict:
    until = datetime.fromisoformat(record["at"]) + timedelta(days=KEPT_DAYS)
    return {
        "id": run.name,
        "at": record["at"],
        "until": until.isoformat(timespec="seconds"),
        "by": record["by"],
        "labels": list(dict.fromkeys(_(t["label"]) for t in record["things"])),
        "count": len(record["things"]),
        "commit": record["commit"],
    }


def _runs(project_id: int) -> list[Path]:
    """The runs of a project, newest first."""
    folder = project_work.folder_of(project_id)
    if not folder.is_dir():
        return []
    return sorted((r for r in folder.iterdir() if _ID.fullmatch(r.name)), reverse=True)


def kept_runs(project) -> list[dict]:
    """What can be brought back, newest first."""
    return [
        summary(run, json.loads((run / _RECORD).read_text()))
        for run in _runs(project.pk)
        if (run / _RECORD).is_file()
    ]


def kept_in(users_root: Path) -> int:
    """How many runs of all projects are kept in this folder of users' data."""
    return sum(1 for _r in (users_root / project_work.FOLDER).glob(f"*/*/{_RECORD}"))


# --------------------------------------------------------------------------
# bring back
# --------------------------------------------------------------------------


@dataclass
class Back:
    """How many entries came back, and which were put beside something newer."""

    root: Path
    things: dict[str, dict]  # the record's, by path
    count: int = 0
    beside: list[dict] = field(default_factory=list)

    def is_whole(self, path: str) -> bool:
        """Whether *path* is one thing that must not be mixed with another."""
        return path in self.things and self.things[path]["whole"]

    def label_of(self, path: str) -> str:
        """What people call the thing that *path* is or lies in, "" for none."""
        around = (self.things.get(p) for p in reversed(and_above(path)))
        return next((_(thing["label"]) for thing in around if thing), "")


def bring_back(project, run_id: str) -> dict:
    """Put what the run *run_id* took back into the project.

    What was made at the same place meanwhile stays as it is: the older thing is
    put beside it, and the answer names it.
    """
    from ._plan import project_folder

    with project_work.alone(project.pk), project_folder(project) as (root, folder):
        run = next((r for r in _runs(project.pk) if r.name == run_id), None)
        if run is None:
            raise NotKept(run_id)
        try:
            back = put_back(root, folder, run)
        except _Closed as closed:
            raise FolderClosed(closed.path, some_back=True) from closed
    logger.info("project %s: %s brought back", project.pk, run_id)
    return {
        "id": run_id,
        "count": back.count,
        "beside": back.beside[:_NAMED],
        "beside_count": len(back.beside),
    }


def put_back(root: Path, folder: int, run: Path) -> Back:
    """Move everything of *run* into the project at *root*, then forget it.

    *folder* is the project's folder, open.
    """
    record = json.loads((run / _RECORD).read_text())
    back = Back(root, {thing["path"]: thing for thing in record["things"]})
    with open_folder(run / "files") as kept:
        for name in sorted(os.listdir(kept)):
            _put_back(kept, name, folder, name, back)
    _delete(run)
    return back


class _Closed(PermissionError):
    """Nothing may be put into the project's folder *path*."""

    def __init__(self, path: str):
        super().__init__(path)
        self.path = path


def _put_back(kept: int, name: str, target: int, path: str, back: Back) -> None:
    if drop_leftover(kept, name):
        return
    try:
        move(kept, name, target)
    except PermissionError as problem:
        raise _Closed(path.removesuffix(name).rstrip("/")) from problem
    except FileExistsError:
        merges = not back.is_whole(path)
        if merges and is_folder(kept, name) and is_folder(target, name):
            with open_folder(kept, [name]) as old, open_folder(target, [name]) as new:
                for child in sorted(os.listdir(old)):
                    _put_back(old, child, new, f"{path}/{child}", back)
            os.rmdir(name, dir_fd=kept)
            return
        new_name = _move_beside(kept, name, target, path, back.root)
        back.beside.append(
            {
                "label": back.label_of(path),
                "path": path,
                "name": new_name,
                "put_at": path.removesuffix(name) + new_name,
            }
        )
    back.count += 1


def _move_beside(kept: int, name: str, target: int, path: str, root: Path) -> str:
    """``v1`` as ``v1.restored``, ``a.md`` as ``a.restored.md``, then ``-2`` ..."""
    stem, ending = (name, "") if is_folder(kept, name) else os.path.splitext(name)
    number = 1
    while True:
        free = f"{stem}.restored{'' if number == 1 else f'-{number}'}{ending}"
        number += 1
        if look(target, free) is not None:
            continue
        _keep_grade(root, path, path.removesuffix(name) + free, is_folder(kept, name))
        try:
            move(kept, name, target, free)
            return free
        except FileExistsError:
            continue


def _keep_grade(root: Path, path: str, new_path: str, folder: bool) -> None:
    """See that what lay at *path* is no more open to an AI at *new_path*.

    The project's rules and the apps' places go by the path, so under its new
    name a confidential thing could count as an ordinary one. It gets a rule of
    its own then, before it is there.
    """
    if not grades.places_known():
        raise _Closed(os.path.dirname(grades.GRADES_FILE))
    grade = grades.grade_of(root, path, folder=folder)
    if grades.rank(grades.grade_of(root, new_path, folder=folder)) < grades.rank(grade):
        try:
            grades.set_grade(root, new_path, grade)
        except PermissionError as problem:
            raise _Closed(os.path.dirname(grades.GRADES_FILE)) from problem


# --------------------------------------------------------------------------
# delete for good
# --------------------------------------------------------------------------


def _delete(folder: Path) -> bool:
    from apps.infra.accounts_app.services.account_deletion import remove_tree_within

    return remove_tree_within(folder.parent, folder)


def forget(project_id: int) -> bool:
    """Delete everything kept for a project (it, or its owner's account, is gone)."""
    return _delete(project_work.folder_of(project_id))


def delete_expired(now: datetime | None = None) -> dict:
    """Delete what was kept :data:`KEPT_DAYS` days, or belongs to no project."""
    from ...models import Project

    now = now or datetime.now(timezone.utc)
    done = {"expired": 0, "orphaned": 0, "busy": 0, "failed": 0}
    if not project_work.base().is_dir():
        return done
    kept = [int(f.name) for f in project_work.base().iterdir() if f.name.isdigit()]
    there = set(Project.objects.filter(pk__in=kept).values_list("pk", flat=True))
    for project_id in kept:
        try:
            if project_id not in there:
                done["orphaned"] += forget(project_id)
                continue
            old = [run for run in _runs(project_id) if _expired(run, now)]
            if old:
                with project_work.alone(project_id):
                    done["expired"] += sum(_delete(run) for run in old)
        except project_work.ProjectBusy:
            done["busy"] += 1  # the next run takes it
        except Exception:  # noqa: BLE001 - one project must not stop the others
            logger.exception("kept things of project %s not deleted", project_id)
            done["failed"] += 1
    return done


def _expired(run: Path, now: datetime) -> bool:
    taken = datetime.strptime(run.name.partition("-")[0], _STAMP)
    return now - taken.replace(tzinfo=timezone.utc) >= timedelta(days=KEPT_DAYS)


# EOF
