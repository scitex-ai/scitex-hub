"""Installed agent skills for the AI Setup page — discovered in-process, cached.

The page used to shell out to ``python -m scitex skills list`` on every cold
request. That cost seconds per request, and it failed as a whole: one
ambiguous namespace (e.g. ``scitex-ui`` declared by both scitex-ui and
scitex-sdk, which the hub installs side by side) made the CLI exit non-zero
with empty stdout, so the pane read "No skills available." although dozens
of packages ship skills.

Discovery now runs in-process through scitex-dev's public registry
(``discover_installed_skills``). When the all-provider read refuses an
ambiguous namespace, each provider is read on its own and only the refused
one is skipped (scitex-dev's policy of never guessing a source is kept).
Results are cached under the installed skill providers' (name, version)
fingerprint, so a request after the first costs one entry-point scan and an
upgrade or install invalidates the cache without a restart.

The page needs no account, so it shows exactly what ``/docs/skills/`` shows:
the public packages, without the hidden texts. ``installed_skill_docs`` holds
that rule for both, and only what is listed here can be read here.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path

from apps.infra.public_app.services.installed_skill_docs import (
    is_hidden_file,
    is_public_package,
)

logger = logging.getLogger(__name__)

#: Entry-point group through which packages declare their skill trees.
SKILL_ENTRY_POINT_GROUP = "scitex_dev.skills"
_ICON = "fas fa-graduation-cap"
_DESCRIPTION_CHARS = 120
_SKIP_PARTS = {"__pycache__", "GITIGNORED"}


@dataclass(frozen=True)
class _Skills:
    fingerprint: tuple
    items: list
    roots: dict  # namespace -> (tree dir, SKILL.md path)


_lock = threading.Lock()
_cached: _Skills | None = None


def installed_fingerprint() -> tuple:
    """(distribution, version) of every installed skill provider, sorted."""
    pairs = set()
    for ep in entry_points(group=SKILL_ENTRY_POINT_GROUP):
        dist = getattr(ep, "dist", None)
        if dist is not None:
            pairs.add((dist.name, dist.version))
    return tuple(sorted(pairs))


def get_skill_items() -> list[dict]:
    """Skill items for the AI Setup pane (discovering on a cold cache)."""
    return _load().items


def cached_skill_items() -> list[dict] | None:
    """Items if the cache matches what is installed now, else None (no discovery)."""
    current = _cached
    if current is not None and current.fingerprint == installed_fingerprint():
        return current.items
    return None


def read_skill(name: str) -> str:
    """Markdown of ``namespace`` (its SKILL.md) or ``namespace:relative/leaf``."""
    namespace, _, leaf = name.partition(":")
    skills = _load()
    if all(item["name"] != name for item in skills.items):
        return ""
    root = skills.roots.get(namespace)
    if root is None:
        return ""
    tree, skill_file = root
    target = skill_file if not leaf else tree / f"{leaf}.md"
    try:
        resolved = target.resolve(strict=True)
        resolved.relative_to(tree.resolve(strict=True))
    except (OSError, ValueError):
        return ""
    try:
        return resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def clear_cache() -> None:
    global _cached
    with _lock:
        _cached = None


def _load() -> _Skills:
    global _cached
    fingerprint = installed_fingerprint()
    current = _cached
    if current is not None and current.fingerprint == fingerprint:
        return current
    with _lock:
        if _cached is not None and _cached.fingerprint == fingerprint:
            return _cached
        records = [
            r for r in _discover_records(fingerprint) if is_public_package(r.owner)
        ]
        _cached = _Skills(
            fingerprint=fingerprint,
            items=_items_from_records(records),
            roots={r.name: (Path(r.path), Path(r.skill_file)) for r in records},
        )
        return _cached


def _discover_records(fingerprint: tuple) -> list:
    from scitex_dev.skill_registry import SkillRegistryError, discover_installed_skills

    try:
        return sorted(discover_installed_skills().records, key=lambda r: r.name)
    except SkillRegistryError as exc:
        logger.warning(
            "AI Setup: all-provider skill discovery refused (%s); reading providers one by one",
            exc,
        )
    records: dict[str, object] = {}
    for distribution, _version in fingerprint:
        try:
            report = discover_installed_skills(package=distribution)
        except SkillRegistryError as exc:
            logger.warning(
                "AI Setup: skipping skill provider %s: %s", distribution, exc
            )
            continue
        for record in report.records:
            records.setdefault(record.name, record)
    return [records[name] for name in sorted(records)]


def _items_from_records(records: list) -> list[dict]:
    items = []
    for record in records:
        tree = Path(record.path)
        first = Path(record.skill_file)
        if not _is_hidden(record.name, first.stem, first):
            items.append(_item(record.name, first))
        for leaf in sorted(tree.rglob("*.md")):
            rel = leaf.relative_to(tree)
            if rel.name == "SKILL.md" and len(rel.parts) == 1:
                continue
            if any(p in _SKIP_PARTS or p.startswith(".") for p in rel.parts[:-1]):
                continue
            name = rel.with_suffix("").as_posix()
            if not _is_hidden(record.name, name, leaf):
                items.append(_item(f"{record.name}:{name}", leaf))
    return items


def _is_hidden(namespace: str, name: str, path: Path) -> bool:
    """Whether the text stays unseen; one that cannot be read does too."""
    try:
        return is_hidden_file(namespace, name, path.read_bytes())
    except OSError:
        logger.warning("AI Setup: %s/%s cannot be read", namespace, name)
        return True


def _item(name: str, path: Path) -> dict:
    return {"name": name, "description": _description(path), "icon": _ICON}


def _description(path: Path) -> str:
    """Frontmatter ``description`` (first line), else the first heading."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        try:
            end = lines.index("---", 1)
        except ValueError:
            end = 0
        if end:
            import yaml

            try:
                meta = yaml.safe_load("\n".join(lines[1:end])) or {}
            except yaml.YAMLError:
                meta = {}
            desc = meta.get("description") if isinstance(meta, dict) else None
            if isinstance(desc, str) and desc.strip():
                return desc.strip().splitlines()[0][:_DESCRIPTION_CHARS]
            lines = lines[end + 1 :]
    for line in lines:
        if line.startswith("#"):
            return line.lstrip("#").strip()[:_DESCRIPTION_CHARS]
    return ""
