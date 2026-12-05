#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""User-facing sources never name internal devices, hosts or server paths.

Operator onboarding review (2026-12-05, new account on prod): the welcome said
"16 GB private, persistent workspace NAS-02". Users see storage by TIER
(Hot / Warm / Cool / Cold) and compute as a service; device names, host names,
cluster/node names, absolute server mount paths and internal meter/table ids
(``workload_sessions``, ``platform_jobs``, ``filesystem_scan``) are internal.

Scanned (what reaches a normal user's browser):
  * Django templates: ``templates/**`` and ``apps/*/*/templates/**``
    ({# #} and {% comment %} blocks are stripped: they never render);
  * TypeScript sources under ``static/**/ts`` and ``apps/*/*/static/**``
    (whole-line ``//`` comments and ``/* */`` blocks are stripped);
  * every translation catalogue (``locale/*/LC_MESSAGES/*.po``, msgid and
    msgstr; ``#`` header/comment lines are skipped).

Not scanned, by design: server-side config, settings, logging, management
commands, deployment, docs and tests — they never reach a user.

A staff/admin-only page may legitimately name a machine. Add it to
``STAFF_ONLY_ALLOWED`` with the reason it is staff-only; nothing else is
allowed.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

INTERNAL_NAME = re.compile(
    r"(?i)("
    r"\bnas-?0\d"  # NAS-02, nas-03, nas02
    r"|\bcompute-0\d"  # compute-03, compute-03-net.scitex.ai
    r"|\bscitex-(?:nas|compute)\b"
    r"|DXP480TPLUS|WATANAS"
    r"|\bspartan\b|unimelb"  # an operator's former cluster
    r"|/opt/scitex"
    r"|/scratch\b"
    r"|/app/data(?![-\w])"  # not scitex-ui's /app/data-table module path
    r"|/storage/(?:hot|warm|cool|cold)\b"
    # Internal meter / table ids (spend page showed them as "Source").
    r"|\bworkload_sessions\b|\bplatform_jobs\b|\bfilesystem_scan\b"
    r")"
)

#: path (relative to the repo) -> why only staff can see it.
STAFF_ONLY_ALLOWED: dict[str, str] = {}

_TEMPLATE_COMMENT = re.compile(
    r"\{#.*?#\}|\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}", re.S
)
_TS_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_TS_LINE_COMMENT = re.compile(r"^\s*//.*$", re.M)
_SKIP_DIRS = {"node_modules", "vendor", "dist", "build", ".vite", "staticfiles"}


def _files(patterns):
    for pattern in patterns:
        for path in sorted(REPO.glob(pattern)):
            parts = set(path.relative_to(REPO).parts)
            if path.is_file() and not parts & _SKIP_DIRS:
                yield path


def _template_text(path: Path) -> str:
    return _TEMPLATE_COMMENT.sub("", path.read_text(encoding="utf-8"))


def _ts_text(path: Path) -> str:
    text = _TS_BLOCK_COMMENT.sub("", path.read_text(encoding="utf-8"))
    return _TS_LINE_COMMENT.sub("", text)


def _po_text(path: Path) -> str:
    return "\n".join(
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if not line.startswith("#")
    )


def _leaks(paths, reader):
    found = []
    for path in paths:
        rel = str(path.relative_to(REPO))
        if rel in STAFF_ONLY_ALLOWED:
            continue
        for lineno, line in enumerate(reader(path).splitlines(), start=1):
            match = INTERNAL_NAME.search(line)
            if match:
                found.append(f"{rel}: {match.group(0)!r} in {line.strip()[:120]!r}")
    return found


TEMPLATES = ("templates/**/*.html", "apps/*/*/templates/**/*.html")
TYPESCRIPT = ("static/**/ts/**/*.ts", "apps/*/*/static/**/*.ts")
CATALOGUES = ("locale/*/LC_MESSAGES/*.po",)


def test_the_pattern_catches_the_reported_leak():
    # Arrange
    reported = "16 GB private, persistent workspace NAS-02"
    # Act
    match = INTERNAL_NAME.search(reported)
    # Assert
    assert match is not None


def test_the_pattern_leaves_tier_wording_alone():
    # Arrange
    tier_wording = "16 GB Cool storage · Hot storage is temporary · /app/data-table"
    # Act
    match = INTERNAL_NAME.search(tier_wording)
    # Assert
    assert match is None


def test_the_scan_sees_the_user_facing_sources():
    # Arrange
    groups = (TEMPLATES, TYPESCRIPT, CATALOGUES)
    # Act
    counts = [sum(1 for _ in _files(group)) for group in groups]
    # Assert
    assert all(count > 0 for count in counts)


def test_user_facing_templates_name_no_internal_host():
    # Arrange
    paths = list(_files(TEMPLATES))
    # Act
    leaks = _leaks(paths, _template_text)
    # Assert
    assert leaks == []


def test_user_facing_typescript_names_no_internal_host():
    # Arrange
    paths = [p for p in _files(TYPESCRIPT) if not p.name.endswith(".d.ts")]
    # Act
    leaks = _leaks(paths, _ts_text)
    # Assert
    assert leaks == []


def test_translations_name_no_internal_host():
    # Arrange
    paths = list(_files(CATALOGUES))
    # Act
    leaks = _leaks(paths, _po_text)
    # Assert
    assert leaks == []


def test_every_allow_listed_file_still_exists():
    # Arrange
    allowed = sorted(STAFF_ONLY_ALLOWED)
    # Act
    missing = [rel for rel in allowed if not (REPO / rel).is_file()]
    # Assert
    assert missing == []


# EOF
