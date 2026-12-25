"""SciTeX skill pages, read by the pane's assistant on any page.

Operator, 2026-12-21/22 (uids 3352-3354; default 1a): an app such as SERI is
mostly a SKILL and the agent decides the rest; "make a figure" means the AI
makes it with FigRecipe. So the model learns how to use SciTeX tools from the
packages' own skill pages, the ones terminal agents read, through ONE
read-only tool, :data:`TOOL_NAME` ``(package, name?, offset?)``, run in the
Hub's process (``scitex_dev.ecosystem.list_skills`` / ``get_skill``, called
per package: ``list_skills()`` with no package raises on the ambiguous
scitex-app / scitex-ui namespaces). It is a page action, not a container
tool: it never starts the user's SciTeX Workspace and is not billed.

* **Which namespaces** (:func:`turn_namespaces`): the page app's (its
  ``/apps/<package>/`` segment, or its registered module's name or
  ``pip_package``), plus :data:`FIGURE_NAMESPACES` whenever figure tools are
  offered (:func:`offered_reader` narrows it to the toolset actually sent).
* **The index** (:func:`skill_index`): one line per namespace from its
  SKILL.md frontmatter ``[WHAT]``/``[WHEN]`` and its MCP pages (by name),
  the page list of :data:`FIGURE_NAMESPACES`' first one, the rule "read the
  package's SKILL.md first, then the page it names for MCP use" (no
  package's frontmatter names agent entry pages, scitex-dev 0.72.0), and the
  figure rule; within ``SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS``.
* **A read**: only a page ``list_skills`` lists for that namespace (nested
  names allowed, no ``..``, no absolute path; scitex-dev refuses a path
  that leaves the tree too), in parts that fit one tool result, with the
  version of the package the page came from.

This is not :mod:`apps.infra.llm_app.skills` (the Hub's own in-code Skill
registry); it only reads pages the installed packages ship.
"""

from __future__ import annotations

import functools
import json
import logging
import re

from django.conf import settings

from .actions import ActionContext, ActionResult, AssistantAction
from .skill_budget import TOOL_NAME, page_budget

logger = logging.getLogger(__name__)
#: The name ``list_skills`` gives a namespace's index (``SKILL.md``).
INDEX = "SKILL"
#: Read when figure tools are offered: FigRecipe's skill (its pages are
#: listed in the index), then the figure standards of scitex-dev.
FIGURE_NAMESPACES = ("figrecipe", "scientific")
#: Characters of the whole index (setting unset or invalid).
DEFAULT_INDEX_CHARS = 3_200
#: Characters of a namespace's ``[WHAT]`` and ``[WHEN]`` in its line, and of
#: one page's description.
WHAT_CHARS = 100
WHEN_CHARS = 70
PAGE_LINE_CHARS = 48
#: A page name: words joined by ``/``, no ``..``, no leading ``/``.
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9][A-Za-z0-9_.-]*)*$")
_TAG = re.compile(r"\[([A-Z]+)\]\s*(.*?)(?=\[[A-Z]+\]|\Z)", re.DOTALL)


def index_chars() -> int:
    """Characters of the skill index in the system text."""
    try:
        value = int(getattr(settings, "SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS", 0))
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else DEFAULT_INDEX_CHARS


def _normal(name: str) -> str:
    return name.strip().lower().replace("_", "-")


@functools.lru_cache(maxsize=256)
def _listing(package: str) -> tuple:
    """``list_skills(package=...)`` as ``((namespace, entries), ...)``; cached
    per process (the pages change only with the installed packages)."""
    if not package:
        return ()
    try:
        from scitex_dev.ecosystem import list_skills

        found = list_skills(package=package)
    except Exception:  # noqa: BLE001 - a broken package must not break the pane
        logger.exception("skill reader: the skills of %r are unreadable", package)
        return ()
    return tuple((ns, tuple(entries)) for ns, entries in found.items())


def pages(namespace: str) -> list[dict]:
    """``list_skills``' entries of *namespace* ([] when it has none)."""
    return list(dict(_listing(namespace)).get(namespace, ()))


def page_names(namespace: str) -> list[str]:
    return [str(e.get("name") or "") for e in pages(namespace)]


def version_of(namespace: str) -> str:
    """``<owner> <version>`` of the package *namespace*'s pages come from."""
    found = pages(namespace)
    if not found:
        return ""
    return (
        f"{found[0].get('owner') or namespace} {found[0].get('version') or ''}".strip()
    )


def namespace_of(package: str) -> str:
    """The skill namespace *package* ships ("" = none): its own name's, else
    its only one."""
    listing = dict(_listing(package))
    wanted = _normal(package)
    for namespace in listing:
        if _normal(namespace) == wanted:
            return namespace
    return next(iter(listing)) if len(listing) == 1 else ""


def page_namespace(page: str) -> str:
    """The skill namespace of the page's app ("" = none)."""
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
        namespace = namespace_of(package)
        if namespace:
            return namespace
    return ""


def turn_namespaces(page: str, *, figures: bool) -> list[str]:
    """The namespaces this turn reads: the page app's, then the figure ones."""
    wanted = [page_namespace(page), *(FIGURE_NAMESPACES if figures else ())]
    return [ns for ns in dict.fromkeys(wanted) if ns and pages(ns)]


# ---- the index -------------------------------------------------------------


def _one_line(text: str, limit: int) -> str:
    """*text* on one line, cut at a word to *limit* characters."""
    flat = " ".join(str(text or "").split())
    if len(flat) <= limit:
        return flat
    cut = flat[: limit - 1].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:.") + "…"


def _whole_lines(text: str, limit: int) -> str:
    """The longest run of whole lines of ``text`` within ``limit`` characters."""
    if len(text) <= limit:
        return text
    cut = text[: limit + 1].rfind("\n")
    return text[:cut] if cut > 0 else text[:limit]


def _tags(description: str) -> dict[str, str]:
    return {tag: body.strip() for tag, body in _TAG.findall(description or "")}


def summary(namespace: str) -> str:
    """What *namespace* is for and when: its SKILL.md ``[WHAT]``/``[WHEN]``."""
    index = next((e for e in pages(namespace) if e.get("name") == INDEX), {})
    description = str(index.get("description") or "")
    tags = _tags(description)
    what, when = tags.get("WHAT", ""), tags.get("WHEN", "")
    if not (what or when):
        return _one_line(description, WHAT_CHARS + WHEN_CHARS)
    parts = [_one_line(what, WHAT_CHARS) if what else ""]
    if when:
        parts.append("When: " + _one_line(when, WHEN_CHARS))
    return " ".join(p for p in parts if p)


def _page_line(entry: dict) -> str:
    tags = _tags(str(entry.get("description") or ""))
    what = tags.get("DETAILS") or tags.get("TOPIC") or entry.get("description") or ""
    return f"- {entry.get('name')}: {_one_line(what, PAGE_LINE_CHARS)}"


def mcp_pages(namespace: str) -> list[str]:
    """The pages whose names say they are about MCP use."""
    return [n for n in page_names(namespace) if "mcp" in n.lower()]


def _namespace_line(namespace: str) -> str:
    line = f"- {namespace} ({version_of(namespace)}): {summary(namespace)}"
    mcp = mcp_pages(namespace)
    return f"{line} MCP pages: {', '.join(mcp)}." if mcp else line


def _rules(namespaces: list[str], reader: bool, compact: bool) -> list[str]:
    if not reader:
        return ["How these SciTeX packages are used is in their skills:"]
    if compact:
        lines = [
            f"Each SciTeX package's skill pages say how to use it; read them "
            f"with {TOOL_NAME}. Before using a package, read its MCP page "
            "(named on its line below); its SKILL.md (no name) only if that "
            "is not enough.",
        ]
    else:
        lines = [
            f"Each SciTeX package's skill pages say how to use it; read them "
            f"with {TOOL_NAME}. Before using a package, read its SKILL.md first "
            "(no name), then its page for MCP use (its MCP pages below, or the "
            "one SKILL.md names).",
        ]
    first = FIGURE_NAMESPACES[0]
    if first not in namespaces:
        return lines
    mcp = mcp_pages(first)
    if compact and mcp:
        # A small budget (skill_budget.small_budget): one page, not two.
        lines.append(
            f"Before your first figure tool call in this answer, read the "
            f"{first} MCP page {mcp[0]} with {TOOL_NAME}, and follow it."
        )
    else:
        lines.append(
            f"Before your first figure tool call in this answer, read the "
            f"{first} SKILL.md and its MCP pages with {TOOL_NAME}; follow "
            "them (and the scientific figure standards when they apply)."
        )
    return lines


def skill_index(
    namespaces: list[str],
    *,
    reader: bool = True,
    max_chars: int | None = None,
    compact: bool = False,
) -> str:
    """The system-text section on the SciTeX skills of this turn ("" = none).

    The heading, the rules and one line per namespace always; then the pages
    of the figure namespace (``name: what``) while they fit *max_chars*
    (default :func:`index_chars`), with a note when some do not. *compact*
    (a destination with a small budget, ``skill_budget.small_budget``): no
    page list, and the figure rule asks for the MCP page only.
    """
    namespaces = [ns for ns in namespaces if ns and pages(ns)]
    if not namespaces:
        return ""
    limit = index_chars() if max_chars is None else max_chars
    head = [
        "## SciTeX skills",
        *_rules(namespaces, reader, compact),
        *(_namespace_line(ns) for ns in namespaces),
    ]
    text = _whole_lines("\n".join(head), limit)
    listed = FIGURE_NAMESPACES[0]
    if compact or not reader or listed not in namespaces:
        return text
    entries = [e for e in pages(listed) if e.get("name") != INDEX]
    lines, used = [], len(text) + len(f"\nPages of {listed}:")
    for entry in entries:
        line = _page_line(entry)
        rest = len(entries) - len(lines) - 1
        note = len(f"\n(+{rest} more: see its SKILL.md)") if rest else 0
        if used + 1 + len(line) + note > limit:
            break
        lines.append(line)
        used += 1 + len(line)
    if not lines:
        return text
    text += f"\nPages of {listed}:\n" + "\n".join(lines)
    if len(lines) < len(entries):
        text += f"\n(+{len(entries) - len(lines)} more: see its SKILL.md)"
    return text


# ---- the reader ------------------------------------------------------------


def page_text(namespace: str, name: object = None) -> str | None:
    """One page of *namespace* (no name: its SKILL.md), or None.

    Only a page ``list_skills`` lists: words joined by ``/``, no ``..``, no
    absolute path, so ``get_skill``'s fuzzy match never picks another file.
    """
    if name in (None, "", INDEX, f"{INDEX}.md"):
        key = None
    elif not isinstance(name, str):
        return None
    else:
        key = name[:-3] if name.endswith(".md") else name
        if not _NAME.match(key) or ".." in key.split("/"):
            return None
        if key not in page_names(namespace):
            return None
    try:
        from scitex_dev.ecosystem import get_skill

        text = get_skill(namespace, key)
    except Exception:  # noqa: BLE001 - SkillRegistryError: outside the tree
        logger.warning("skill reader: %s/%s refused", namespace, key)
        return None
    return text if isinstance(text, str) else None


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


def _read(namespaces: tuple, ctx: ActionContext, args: dict) -> ActionResult:
    package, name = args.get("package"), args.get("name")
    if package not in namespaces:
        return ActionResult(
            {
                "ok": False,
                "error": f"{package!r} is not a skill read in this turn.",
                "packages": list(namespaces),
            }
        )
    text = page_text(package, name)
    if text is None:
        return ActionResult(
            {
                "ok": False,
                "error": f"{name!r} is not a page of the {package} skill.",
                "pages": page_names(package),
            }
        )
    offset = args.get("offset", 0)
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        offset = 0
    data = {
        "ok": True,
        "package": package,
        "name": name or INDEX,
        "version": version_of(package),
    }
    # A skill page's own allowance, larger than an ordinary result's
    # (skill_budget.py), so a page comes back in one call.
    budget = page_budget(ctx)
    # The text's room in one result: the budget less the rest of the JSON.
    room = max(200, budget - len(json.dumps(data, ensure_ascii=False)) - 40)
    part, following = _chunk(text, offset, room)
    data["text"] = part
    if following is not None:
        data["next_offset"] = following
    return ActionResult(data, result_chars=budget)


def skill_actions(ctx: ActionContext, *, figures: bool) -> list[AssistantAction]:
    """:data:`TOOL_NAME` over this turn's namespaces ([] when there is none).

    *figures*: figure tools are offered this turn (FigRecipe's skill and the
    figure standards are read too).
    """
    namespaces = turn_namespaces(ctx.page, figures=figures)
    if not namespaces:
        return []
    return [
        AssistantAction(
            name=TOOL_NAME,
            app="SciTeX",
            title=TOOL_NAME,
            description=(
                "Read one page of a SciTeX package's skill (the index is in the "
                "system text). No name: the package's SKILL.md. Read-only. A "
                "long page comes in parts: call again with next_offset."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "package": {"type": "string", "enum": namespaces},
                    "name": {
                        "type": "string",
                        "description": "A page name from the index or SKILL.md, "
                        "e.g. a nested 'dir/page'; omit for SKILL.md.",
                    },
                    "offset": {"type": "integer", "minimum": 0},
                },
                "required": ["package"],
            },
            run=functools.partial(_read, tuple(namespaces)),
            needs_project=False,
        )
    ]


def offered_reader(ctx: ActionContext, actions: list) -> list:
    """*actions* with the reader narrowed to the figure tools actually sent.

    The tool budget (tool_budget.py) or a gate may leave the figure tools
    out; then the figure skills are not read either. No reader in
    *actions*: unchanged.
    """
    from .container_operations import FIGURE_GROUPS

    if not any(a.name == TOOL_NAME for a in actions):
        return actions
    figures = any(a.container and a.package in FIGURE_GROUPS for a in actions)
    fresh = skill_actions(ctx, figures=figures)
    out = []
    for action in actions:
        if action.name != TOOL_NAME:
            out.append(action)
        elif fresh:
            out.append(fresh[0])
    return out


def reader_namespaces(actions) -> list[str] | None:
    """The namespaces of the reader in *actions* (None: no reader offered)."""
    for action in actions or ():
        if action.name == TOOL_NAME:
            return list(action.parameters["properties"]["package"]["enum"])
    return None


# EOF
