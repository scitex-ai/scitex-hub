#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Capabilities of installed packages, read from the skills they ship.

Every SciTeX package ships ``<package>/_skills/<skill-name>/SKILL.md`` with a
front matter ``description`` in three marked parts (``[WHAT]``, ``[WHEN]``,
``[HOW]``) and numbered topic files beside it. Nothing is written again here:

* level 0 is the ``[WHAT]`` sentence of the header;
* level 1 is the whole header description and the ``SKILL.md`` body;
* level 2 adds every topic file.

Only installed packages are read, from their own package directory. A skill
whose name ends in ``-private`` is never served. When two installed packages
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


def _skill_dirs() -> list:
    """``(distribution, skill directory)`` for every installed skill."""
    found = []
    owners = {top: sorted(d)[0] for top, d in metadata.packages_distributions().items()}
    # An editable install lists no top-level package; its name gives it.
    for dist in metadata.distributions():
        name = dist.metadata["Name"] or ""
        owners.setdefault(_norm(name).replace("-", "_"), name)
    for top, owner in sorted(owners.items()):
        if not top or top.startswith("_") or "." in top:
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
    description, body = _header(
        (skill / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    )
    topics, size = [], 0
    for path in sorted(skill.rglob("*.md")):
        if path.name == "SKILL.md" or size > MAX_SKILL_BYTES:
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
            if name.endswith("-private"):
                continue
            held = chosen.get(name)
            if held is None or (dist == _norm(name) and held[0] != _norm(name)):
                chosen[name] = (dist, skill)
        _SKILLS = {
            name: {"distribution": dist, **_read(skill)}
            for name, (dist, skill) in sorted(chosen.items())
        }
    return _SKILLS


def detail(skill: dict, level: int) -> str | None:
    """The text a level adds: none, the header and index, or everything."""
    if level <= 0:
        return None
    parts = [skill["description"], skill["body"]]
    if level >= 2:
        parts.extend(f"## {name}\n{text.strip()}" for name, text in skill["topics"])
    return "\n\n".join(part for part in parts if part)


# EOF
