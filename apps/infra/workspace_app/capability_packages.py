#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Capabilities of installed packages, read from the skills they ship.

Every SciTeX package ships ``<package>/_skills/<skill-name>/SKILL.md`` with a
front matter ``description`` in three marked parts (``[WHAT]``, ``[WHEN]``,
``[HOW]``) and numbered topic files beside it. Nothing is written again here:

* level 0 is the ``[WHAT]`` sentence of the header;
* level 1 is the whole header description and the ``SKILL.md`` body;
* level 2 adds every topic file.

Only installed packages are read, from their own package directory. Nothing
private is served: not a skill or a distribution whose name ends in
``-private``, not a folder named ``private`` (or ending in ``-private``) inside
a skill, and not a file or skill folder that is a link to somewhere outside
the package's own ``_skills`` directory. When two installed packages
ship the same skill name, the one whose distribution has that name wins, and
otherwise the first by distribution name.
"""

from __future__ import annotations

import re
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path

MAX_SKILL_BYTES = 2_000_000
_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)
_LOOSE = re.compile(r"^description:[ \t]*[|>]?[ \t]*(.*?)(?=^[A-Za-z_-]+:|\Z)", re.M | re.S)
_WHAT = re.compile(r"\[WHAT\]\s*(.*?)\s*(?=\[WHEN\]|\[HOW\]|\Z)", re.S)

_SKILLS: dict | None = None


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def is_private(name: str) -> bool:
    """A skill, distribution or folder name that marks private material."""
    name = _norm(name)
    return name == "private" or name.endswith("-private")


def _inside(path: Path, root: Path) -> bool:
    """``path`` really is under ``root`` once every link is followed."""
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _skill_dirs() -> list:
    """``(distribution, skill directory)`` for every installed skill."""
    found = []
    owners = {top: sorted(d)[0] for top, d in metadata.packages_distributions().items()}
    # An editable install lists no top-level package; its name gives it.
    for dist in metadata.distributions():
        name = dist.metadata["Name"] or ""
        owners.setdefault(_norm(name).replace("-", "_"), name)
    for top, owner in sorted(owners.items()):
        if not top or top.startswith("_") or "." in top or is_private(owner):
            continue
        try:
            spec = find_spec(top)
        except (ImportError, ValueError):
            continue
        for location in getattr(spec, "submodule_search_locations", None) or ():
            root = Path(location) / "_skills"
            if not root.is_dir():
                continue
            for skill in sorted(root.iterdir()):
                if is_private(skill.name) or not _inside(skill, root):
                    continue
                if (skill / "SKILL.md").is_file():
                    found.append((_norm(owner), skill))
    return found


def _header(text: str) -> tuple:
    """``(description, body)`` of a ``SKILL.md``."""
    import yaml

    match = _FRONT.match(text)
    if not match:
        return "", text
    try:
        front = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        front = {}
    description = front.get("description") if isinstance(front, dict) else ""
    if not description:
        # A header that is not valid YAML (an unquoted colon) still has the line.
        loose = _LOOSE.search(match.group(1))
        description = loose.group(1) if loose else ""
    return " ".join(str(description or "").split()), match.group(2)


def what_of(description: str) -> str:
    """The ``[WHAT]`` part, or the first sentence when the parts are unmarked."""
    match = _WHAT.search(description)
    if match:
        return match.group(1)
    return description.split(". ")[0]


def _read(skill: Path) -> dict:
    index = skill / "SKILL.md"
    description, body = _header(
        index.read_text(encoding="utf-8", errors="replace")
        if _inside(index, skill)
        else ""
    )
    topics, size = [], 0
    for path in sorted(skill.rglob("*.md")):
        if path.name == "SKILL.md" or size > MAX_SKILL_BYTES:
            continue
        folders = path.relative_to(skill).parts[:-1]
        if any(is_private(part) for part in folders) or not _inside(path, skill):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        size += len(text)
        topics.append((path.relative_to(skill).as_posix(), text))
    return {"description": description, "body": body.strip(), "topics": topics}


def skills() -> dict:
    """Installed skills by name (cached per process)."""
    global _SKILLS
    if _SKILLS is None:
        chosen: dict = {}
        for dist, skill in _skill_dirs():
            name = skill.name
            held = chosen.get(name)
            if held is None or (dist == _norm(name) and held[0] != _norm(name)):
                chosen[name] = (dist, skill)
        _SKILLS = {
            name: {"distribution": dist, **_read(skill)}
            for name, (dist, skill) in sorted(chosen.items())
        }
    return _SKILLS


def detail(skill: dict, level: int, leave_out=()) -> str | None:
    """The text a level adds: none, the header and index, or everything.

    *leave_out*: topic files that are not given.
    """
    if level <= 0:
        return None
    parts = [skill["description"], skill["body"]]
    if level >= 2:
        parts.extend(
            f"## {name}\n{text.strip()}"
            for name, text in skill["topics"]
            if name not in leave_out
        )
    return "\n\n".join(part for part in parts if part)


# EOF
