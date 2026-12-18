"""Every .po catalogue compiles: no (msgctxt, msgid) appears twice.

``msgfmt`` (what ``compilemessages`` runs) refuses a catalogue with a
duplicate message definition, so one duplicate silently leaves the whole
language on stale or no translations. Found on dev 2026-12-12: "Start free"
was defined twice in locale/ja. Parsed here without gettext, so the check
runs where ``msgfmt`` is not installed.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOGUES = sorted((REPO_ROOT / "locale").glob("*/LC_MESSAGES/django.po"))


def _entries(path: Path):
    """Yield (line, msgctxt, msgid) for each active entry, multi-line aware."""
    lines = path.read_text(encoding="utf-8").split("\n")
    context = None
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("msgctxt "):
            context = ast.literal_eval(line[len("msgctxt ") :])
        elif line.startswith("msgid "):
            start = index + 1
            parts = [ast.literal_eval(line[len("msgid ") :])]
            while index + 1 < len(lines) and lines[index + 1].startswith('"'):
                index += 1
                parts.append(ast.literal_eval(lines[index]))
            msgid = "".join(parts)
            if msgid:
                yield start, context, msgid
            context = None
        index += 1


@pytest.mark.parametrize("catalogue", CATALOGUES, ids=lambda p: p.parts[-3])
def test_no_message_is_defined_twice(catalogue):
    # Arrange
    seen = defaultdict(list)
    # Act
    for line, context, msgid in _entries(catalogue):
        seen[(context, msgid)].append(line)
    duplicates = {key: lines for key, lines in seen.items() if len(lines) > 1}
    # Assert
    assert duplicates == {}
