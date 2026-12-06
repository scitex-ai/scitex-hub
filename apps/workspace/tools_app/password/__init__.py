"""Password generator: the rule set and the reference implementations.

One rule set (``rules.json``: alphabets, defaults, limits) feeds three surfaces:

* the page ``/apps/tools/generate-password/``, which generates in the browser
  and sends nothing;
* ``GET /api/v1/hub/password-rules``, which returns the rules and the reference
  code as text, for a program that wants to generate on its own machine;
* ``POST /api/v1/hub/passwords/generate``, which generates on the server with
  ``reference.py`` (Python ``secrets``) and returns the values once. They are
  never stored or logged.
"""

from __future__ import annotations

import json
from pathlib import Path

_HERE = Path(__file__).resolve().parent

PAGE_PATH = "/apps/tools/generate-password/"
GENERATE_PATH = "/api/v1/hub/passwords/generate"
RULES_PATH = "/api/v1/hub/password-rules"


def rules() -> dict:
    """The rule set: alphabets, defaults and limits (a fresh dict each call)."""
    return json.loads((_HERE / "rules.json").read_text(encoding="utf-8"))


def snippets() -> dict:
    """The reference implementations, as source text keyed by language."""
    return {
        "javascript": (_HERE / "reference.javascript").read_text(encoding="utf-8"),
        "python": (_HERE / "reference.py").read_text(encoding="utf-8"),
    }
