#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Application code never clears the whole default cache.

Django's ``RedisCache.clear()`` is ``FLUSHDB``: it empties every key in the
default cache's Redis database, whatever its ``KEY_PREFIX`` -- rate limits,
idempotency replays, warmed pages, and (before sessions moved to
``cached_db``) every sign-in. A proof script that called ``cache.clear()``
signed every dev user out. Delete the keys you own (``cache.delete`` /
``cache.delete_many``) instead.

Tests may clear the cache: they run against a private, throwaway one. This
gate walks the source with ``ast`` (no regex), so a dict's ``.clear()`` or a
comment never trips it. It flags:

- ``cache.clear()`` where ``cache`` is ``django.core.cache.cache``;
- ``caches["default"].clear()`` / ``caches[DEFAULT_CACHE_ALIAS].clear()``;
- ``django.core.cache.cache.clear()`` spelled out.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNED = ("apps", "config", "src", "scripts", "lib", "deployment")
DEFAULT_ALIASES = {"default", "DEFAULT_CACHE_ALIAS"}


def _is_test_file(path: Path) -> bool:
    rel = path.relative_to(ROOT).parts
    return (
        "tests" in rel
        or path.name.startswith("test_")
        or path.name.endswith("_test.py")
        or path.name == "conftest.py"
    )


def _django_cache_names(tree: ast.AST) -> tuple[set[str], set[str]]:
    """Local names bound to ``django.core.cache.cache`` and ``.caches``."""
    cache_names, caches_names = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "django.core.cache":
            for alias in node.names:
                local = alias.asname or alias.name
                if alias.name == "cache":
                    cache_names.add(local)
                elif alias.name == "caches":
                    caches_names.add(local)
    return cache_names, caches_names


def _alias_of(index: ast.AST) -> str | None:
    if isinstance(index, ast.Constant) and isinstance(index.value, str):
        return index.value
    if isinstance(index, ast.Name):
        return index.id
    if isinstance(index, ast.Attribute):
        return index.attr
    return None


def _is_default_cache(target: ast.AST, cache_names, caches_names) -> bool:
    if isinstance(target, ast.Name):
        return target.id in cache_names
    if isinstance(target, ast.Attribute):
        return ast.unparse(target) == "django.core.cache.cache"
    if isinstance(target, ast.Subscript):
        holder = target.value
        held = (isinstance(holder, ast.Name) and holder.id in caches_names) or (
            isinstance(holder, ast.Attribute)
            and ast.unparse(holder) == "django.core.cache.caches"
        )
        return held and _alias_of(target.slice) in DEFAULT_ALIASES
    return False


def default_cache_clears(source: str) -> list[int]:
    """Line numbers where ``source`` clears the default Django cache."""
    tree = ast.parse(source)
    cache_names, caches_names = _django_cache_names(tree)
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "clear"
        and _is_default_cache(node.func.value, cache_names, caches_names)
    ]


def _application_sources():
    for top in SCANNED:
        base = ROOT / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "node_modules" in path.parts or _is_test_file(path):
                continue
            yield path


def test_detector_flags_every_spelling_of_a_default_clear():
    # Arrange
    source = (
        "import django.core.cache\n"
        "from django.core.cache import cache, caches as cs\n"
        "from django.core.cache import DEFAULT_CACHE_ALIAS\n"
        "cache.clear()\n"
        "cs['default'].clear()\n"
        "cs[DEFAULT_CACHE_ALIAS].clear()\n"
        "django.core.cache.cache.clear()\n"
    )
    # Act
    lines = default_cache_clears(source)
    # Assert
    assert lines == [4, 5, 6, 7]


def test_detector_ignores_dicts_and_other_aliases():
    # Arrange
    source = (
        "from django.core.cache import caches\n"
        "cache = {}\n"
        "cache.clear()\n"
        "caches['sessions'].delete('k')\n"
        "caches['local'].clear()\n"
        "self.cache.clear()\n"
    )
    # Act
    lines = default_cache_clears(source)
    # Assert
    assert lines == []


def test_application_code_never_clears_the_default_cache():
    # Arrange
    sources = list(_application_sources())
    # Act
    offenders = [
        f"{path.relative_to(ROOT)}:{line}"
        for path in sources
        for line in default_cache_clears(path.read_text(encoding="utf-8"))
    ]
    # Assert
    assert len(sources) > 100 and offenders == [], (
        "default-cache clear() signs every user out when sessions use the "
        f"cache and flushes all of Redis db0; delete your own keys: {offenders}"
    )
