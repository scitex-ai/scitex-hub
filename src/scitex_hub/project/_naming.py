"""Project name rules: a project name is a repository name, not a label.

The name identifies a project as ``owner/name``. It is the same string a
GitHub or Gitea repository carries and is part of the URL. So it follows
GitHub's repository-name rules, and free text such as "My Paper, final" is
refused. A human-readable label goes in the project's ``title``.

Mirrored from GitHub (new-repository form: "Repository names can only contain
ASCII letters, digits, and the characters ., -, and _"):
- ASCII letters, digits, ``-``, ``_`` and ``.`` only, so no spaces or commas;
- at most 100 characters;
- not made only of periods (``.``, ``..``);
- not ending in ``.git``.

Added because the hub needs them, not because GitHub does:
- no leading period: the project becomes a directory in the owner's home,
  where ``.ssh`` or ``.config`` would be a hidden folder or collide with
  dotfiles (this also covers GitHub's "not only periods");
- no leading hyphen: the name reaches git and shell commands, where ``-x``
  would read as an option;
- ``api`` and ``settings`` are fixed routes under ``/<owner>/``;
- Gitea, which hosts the repositories, also refuses names ending in
  ``.wiki``, ``.rss`` or ``.atom``.

This module is the single authority for the rule. It is pure Python (no
Django), so the CLI and Python API check a name before calling the server, and
the server's ``Project.save`` imports the same function.
"""

from __future__ import annotations

import re
import unicodedata

MAX_LENGTH = 100  # GitHub's repository-name limit

RESERVED_NAMES = frozenset({"api", "settings"})  # fixed routes under /<owner>/
RESERVED_SUFFIXES = (".git", ".wiki", ".rss", ".atom")  # .git: GitHub; rest: Gitea

_ALLOWED = re.compile(r"[A-Za-z0-9._-]+")


def validate_project_name(name) -> tuple[bool, str | None]:
    """Return ``(True, None)`` for a valid project name, else ``(False, why)``."""
    if not isinstance(name, str) or not name.strip():
        return False, "Project name cannot be empty."
    if len(name) > MAX_LENGTH:
        return False, f"Project name must be {MAX_LENGTH} characters or fewer."
    if not _ALLOWED.fullmatch(name):
        return False, (
            "Project name can only contain letters, numbers, hyphens (-), "
            "underscores (_) and periods (.), like a GitHub repository name; "
            "no spaces or commas. Put a readable title in the title field."
        )
    if name[0] in ".-":
        return False, "Project name cannot start with a period or a hyphen."
    lowered = name.lower()
    if lowered in RESERVED_NAMES:
        return False, f"'{name}' is reserved. Choose another project name."
    if lowered.endswith(RESERVED_SUFFIXES):
        return False, (
            "Project name cannot end with " + ", ".join(RESERVED_SUFFIXES) + "."
        )
    return True, None


def suggest_project_name(text: str, fallback: str = "project") -> str:
    """Turn free text into a valid project name (no uniqueness check).

    ``"Record Forward, Verify Backward"`` -> ``"record-forward-verify-backward"``.
    """
    ascii_text = (
        unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    )
    candidate = re.sub(r"[^a-z0-9_.]+", "-", ascii_text.lower())
    candidate = candidate[:MAX_LENGTH].strip("-_.")
    if not candidate or not validate_project_name(candidate)[0]:
        candidate = fallback
    return candidate


# EOF
