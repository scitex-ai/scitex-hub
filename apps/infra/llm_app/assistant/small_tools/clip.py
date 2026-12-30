"""Files added with the paper clip become files of the project.

The pane uploads them to the person's downloads folder, where no tool of a
project finds them, and told the AI a path on the server. Now they are copied
into the project's ``data`` folder before the AI is asked, and the message
names them as the project does. Without a project there is one to be made: a
person on the first page has none, and does not know that he needs one.
"""

from __future__ import annotations

import filecmp
import logging
import re
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

#: What the pane writes between the person's text and the paths (attachments.ts).
HEAD = "Attached files (saved in the user's workspace):\n"
FOLDER = "data"


def split(prompt: str) -> tuple[str, list[str]]:
    """The person's own text, and the paths the pane put under it."""
    text, _head, paths = (prompt or "").partition(HEAD)
    lines = (line.strip().removeprefix("- ") for line in paths.splitlines())
    return text.strip(), [line for line in lines if line]


def _uploaded(user, paths: list[str]) -> list[Path]:
    """Those of *paths* that are files in this user's own downloads folder."""
    from config.data_roots import user_data_dir

    downloads = (user_data_dir(user.username) / "downloads").resolve()
    found = []
    for path in paths:
        file = Path(path)
        if file.is_absolute() and file.is_file():
            if file.resolve().is_relative_to(downloads):
                found.append(file.resolve())
    return found


def _own_name(source: Path) -> str:
    """The name the person knows. The same file added again is uploaded as
    "hannou_1.csv" beside "hannou.csv"; it is still his hannou.csv."""
    again = re.fullmatch(r"(.+)_\d+", source.stem)
    first = source.with_name(f"{again[1]}{source.suffix}") if again else None
    if first and first.is_file() and filecmp.cmp(first, source, shallow=False):
        return first.name
    return source.name


def _free_name(folder: Path, source: Path) -> tuple[Path, bool]:
    """Where *source* goes, and whether the very file is there already."""
    name = Path(_own_name(source))
    target, count = folder / name, 0
    while target.exists() or target.is_symlink():
        if target.is_file() and not target.is_symlink():
            if filecmp.cmp(source, target, shallow=False):
                return target, True
        count += 1
        target = folder / f"{name.stem}_{count}{name.suffix}"
    return target, False


def adopt(user, project, prompt: str) -> tuple[str, list[str]]:
    """Copy the message's files into *project*; the new message, and their paths.

    The message stays as it is when nothing was attached, or when the person
    may not change the project.
    """
    from apps.infra.hub_api import _transfer
    from apps.infra.project_app.services import file_changes

    text, given = split(prompt)
    files = _uploaded(user, given)
    if not files or project is None or not project.can_edit(user):
        return prompt, []
    root = file_changes.project_root(project)
    if root is None or not Path(root).is_dir():
        return prompt, []
    root = Path(root)
    folder = root / FOLDER
    if not folder.resolve().is_relative_to(root.resolve()):
        return prompt, []
    placed = []
    with file_changes.recorded(
        project, actor=file_changes.ACTOR_USER, source="assistant"
    ):
        folder.mkdir(exist_ok=True)
        for file in files:
            target, there = _free_name(folder, file)
            if not there:
                _transfer.storage_gate(user, [file.stat().st_size])
                shutil.copyfile(file, target)
            placed.append(target.relative_to(root).as_posix())
    names = "\n".join(placed)
    said = f"{text}\n\nFiles added to the project with this message:\n{names}"
    return said.strip(), placed


# EOF
