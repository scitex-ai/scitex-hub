"""The open app's SKILL, read by the pane's assistant.

Operator, 2026-12-21 (uids 3352-3354): an app such as SERI is mostly a SKILL,
and the agent decides the rest ("make a figure" = the AI makes it with
FigRecipe and says it is done). SciTeX packages export their skill through
the ``scitex_dev.skills`` entry point group (``seri = "seri"``,
``scitex-cv = "scitex_cv"``), laid out as::

    <package dir>/_skills/<entry point name>/SKILL.md   (the index)
    <package dir>/_skills/<entry point name>/NN_*.md    (the leaf files)

On an app page the system text carries the index (:func:`skill_section`,
within ``SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS``), and the model reads a leaf
file on demand with the read-only ``app_skill_read`` tool
(:func:`skill_actions`). Nothing here names an app: the package is the page's
``/apps/<package>/`` segment, or its registered module's ``pip_package``.

This is not :mod:`apps.infra.llm_app.skills` (the Hub's own in-code Skill
registry); it only reads files the installed packages ship.
"""

from __future__ import annotations

import functools
import json
import logging
import re
from importlib.metadata import entry_points
from importlib.resources import files
from pathlib import Path
from typing import Callable

from django.conf import settings

from .actions import ActionContext, ActionResult, AssistantAction, max_result_chars

logger = logging.getLogger(__name__)

#: The entry point group SciTeX packages export their skills through.
SKILLS_GROUP = "scitex_dev.skills"
#: The index file of a skill folder.
INDEX = "SKILL.md"
#: Characters of the skill index in the system text (setting unset or invalid).
DEFAULT_INDEX_CHARS = 4000
#: The pane's tool that reads one file of the open app's skill.
TOOL_NAME = "app_skill_read"
#: A leaf file the tool may read: a plain ``*.md`` name, no folder, no dots.
_LEAF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.md$")
_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)

#: Finds a package's skill folder: ``finder(package) -> Path | None``.
Finder = Callable[[str], "Path | None"]


def index_chars() -> int:
    """Characters of the skill index sent in the system text."""
    try:
        value = int(getattr(settings, "SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS", 0))
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else DEFAULT_INDEX_CHARS


def _names(package: str) -> set[str]:
    return {package, package.replace("_", "-")}


@functools.lru_cache(maxsize=256)
def installed_skill_dir(package: str) -> Path | None:
    """The skill folder an installed package exports for ``package``, or None.

    The entry point named ``package`` (or with ``_`` as ``-``) in
    :data:`SKILLS_GROUP`; its folder is ``_skills/<entry point name>/`` in the
    module it points at, else the module's only ``_skills`` folder with an
    index (``scitex-plt`` ships ``figrecipe``). Cached per process; never raises.
    """
    if not package:
        return None
    wanted = _names(package)
    try:
        found = [ep for ep in entry_points(group=SKILLS_GROUP) if ep.name in wanted]
    except Exception:  # noqa: BLE001 - a broken distribution must not break the pane
        logger.exception("app skill: entry points of %s unreadable", SKILLS_GROUP)
        return None
    for ep in found:
        try:
            root = Path(str(files(ep.value))) / "_skills"
        except Exception:  # noqa: BLE001 - not importable: no skill
            logger.warning("app skill: %s=%s is not importable", ep.name, ep.value)
            continue
        named = root / ep.name
        if (named / INDEX).is_file():
            return named
        only = [d for d in root.glob("*") if (d / INDEX).is_file()]
        if len(only) == 1:
            return only[0]
    return None


def app_skill_dir(package: str, *, finder: Finder | None = None) -> Path | None:
    """The skill folder of ``package`` (it holds a ``SKILL.md``), or None.

    *finder* maps a package to a candidate folder (default: the installed
    packages' entry points, :func:`installed_skill_dir`).
    """
    try:
        folder = (finder or installed_skill_dir)(package) if package else None
    except Exception:  # noqa: BLE001 - never raise into the pane
        logger.exception("app skill: lookup of %r failed", package)
        return None
    if folder is None or not (Path(folder) / INDEX).is_file():
        return None
    return Path(folder)


def _split_frontmatter(text: str) -> tuple[str, str]:
    """``(description, body)``: the frontmatter's description and the rest."""
    match = _FRONTMATTER.match(text)
    if not match:
        return "", text
    body = text[match.end() :]
    try:
        import yaml

        meta = yaml.safe_load(match.group(1))
    except Exception:  # noqa: BLE001 - unreadable frontmatter: keep the body
        return "", body
    description = meta.get("description") if isinstance(meta, dict) else None
    return (description.strip() if isinstance(description, str) else ""), body


def _trim_lines(text: str, limit: int) -> str:
    """The longest run of whole lines of ``text`` within ``limit`` characters."""
    if len(text) <= limit:
        return text
    head = text[: limit + 1]
    cut = head.rfind("\n")
    return head[:cut].rstrip() if cut > 0 else ""


def trimmed_note() -> str:
    return (
        f"[The index is cut here to fit. More files exist: read {INDEX} whole, "
        f"or any file it names, with {TOOL_NAME}.]"
    )


def skill_index(
    package: str, *, max_chars: int | None = None, finder: Finder | None = None
) -> str:
    """``SKILL.md`` of ``package`` for the model; "" when it has none.

    The YAML frontmatter is dropped but its ``description`` is kept as the
    first paragraph. Cut at a line boundary to ``max_chars`` (default
    :func:`index_chars`), with a note that more files exist.
    """
    folder = app_skill_dir(package, finder=finder)
    if folder is None:
        return ""
    try:
        raw = (folder / INDEX).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        logger.warning("app skill: %s of %r unreadable", INDEX, package)
        return ""
    description, body = _split_frontmatter(raw)
    text = "\n\n".join(p for p in (description, body.strip()) if p)
    limit = index_chars() if max_chars is None else max_chars
    if len(text) <= limit:
        return text
    note = trimmed_note()
    kept = _trim_lines(text, max(0, limit - len(note) - 2))
    return f"{kept}\n\n{note}" if kept else note[:limit]


def skill_files(package: str, *, finder: Finder | None = None) -> list[str]:
    """The ``*.md`` file names of the skill folder, sorted ([] without a skill)."""
    folder = app_skill_dir(package, finder=finder)
    if folder is None:
        return []
    return sorted(
        p.name for p in folder.iterdir() if p.is_file() and _LEAF.match(p.name)
    )


def skill_file(
    package: str, name: object, *, finder: Finder | None = None
) -> str | None:
    """One file of the skill folder, or None.

    Only a plain ``*.md`` name listed in the folder: no slash, no ``..``.
    """
    if not isinstance(name, str) or not _LEAF.match(name) or ".." in name:
        return None
    if name not in skill_files(package, finder=finder):
        return None
    folder = app_skill_dir(package, finder=finder)
    try:
        return (folder / name).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def page_skill_package(page: str, *, finder: Finder | None = None) -> str:
    """The package whose skill the page's app ships ("" = none).

    The page's ``/apps/<package>/`` segment, else its registered module's
    ``pip_package``.
    """
    from .app_operations import page_package

    segment = page_package(page)
    if not segment:
        return ""
    candidates = [segment]
    try:
        from .app_prompt import app_module

        module = app_module({"ctx_path": page})
    except Exception:  # noqa: BLE001 - the registry is optional here
        module = None
    if module is not None:
        candidates += [module.name, getattr(module, "pip_package", "") or ""]
    for package in dict.fromkeys(c for c in candidates if c):
        if app_skill_dir(package, finder=finder) is not None:
            return package
    return ""


def skill_section(
    package: str,
    *,
    max_chars: int | None = None,
    can_act: bool = True,
    finder: Finder | None = None,
) -> str:
    """The system-text section that carries the app's skill index ("" = none).

    The whole section stays within ``max_chars`` (default :func:`index_chars`).
    """
    limit = index_chars() if max_chars is None else max_chars
    header = f"## App skill: {package}"
    if can_act:
        header += (
            f"\nThis is the index of the app's skill. Read any file it names with "
            f"the {TOOL_NAME} tool before doing that kind of work."
        )
    index = skill_index(
        package, max_chars=max(0, limit - len(header) - 2), finder=finder
    )
    return f"{header}\n\n{index}" if index else ""


def _chunk(text: str, offset: int, room: int) -> tuple[str, int | None]:
    """Whole lines of ``text`` from ``offset`` whose JSON fits in ``room``;
    the next offset, or None at the end."""
    rest = text[offset:]
    if len(json.dumps(rest, ensure_ascii=False)) <= room:
        return rest, None
    taken, size = [], 2
    for line in rest.splitlines(keepends=True):
        width = len(json.dumps(line, ensure_ascii=False)) - 2
        if size + width > room and taken:
            break
        taken.append(line if size + width <= room else line[: room // 2])
        size += width
    part = "".join(taken)
    return part, offset + len(part)


def _read(package: str, finder: Finder | None, ctx: ActionContext, args: dict):
    name = args.get("name")
    text = skill_file(package, name, finder=finder)
    if text is None:
        return ActionResult(
            {
                "ok": False,
                "error": f"{name!r} is not a file of the {package} skill.",
                "files": skill_files(package, finder=finder),
            }
        )
    offset = args.get("offset", 0)
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        offset = 0
    # Room for the text inside one result (the rest of the JSON is short).
    part, following = _chunk(text, offset, max(200, max_result_chars() - 160))
    data = {"ok": True, "name": name, "text": part}
    if following is not None:
        data["next_offset"] = following
    return ActionResult(data)


def skill_actions(
    ctx: ActionContext, *, finder: Finder | None = None
) -> list[AssistantAction]:
    """``app_skill_read`` on an app page whose package ships a skill; else []."""
    package = page_skill_package(ctx.page, finder=finder)
    names = skill_files(package, finder=finder) if package else []
    if not names:
        return []
    return [
        AssistantAction(
            name=TOOL_NAME,
            app=package,
            title="Read the app's skill",
            description=(
                "Read one file of this app's skill (its index is in the system "
                "text). Read-only. A long file comes in parts: call again with "
                "next_offset."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "enum": names},
                    "offset": {"type": "integer", "minimum": 0},
                },
                "required": ["name"],
            },
            run=functools.partial(_read, package, finder),
            needs_project=False,
        )
    ]


# EOF
