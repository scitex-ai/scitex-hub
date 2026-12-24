"""The story on the first page: one number of the example paper and its data.

Its numbers are read from the files of the example paper that ships with the Hub
(``project_app/showcase_payload``, the project behind ``/demo/``) and compared
again here: the number is computed from the table once more, and the files of the
run must still have the hashes that it recorded. When anything differs there is
no story, and the page stands as it did before.

``settings.LANDING_STORY_ENABLED`` switches it on.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import re
from functools import lru_cache
from pathlib import Path

from django.conf import settings

logger = logging.getLogger("scitex")

EXAMPLE = Path(__file__).resolve().parents[2] / "project_app/showcase_payload"
CLAIM = "sample_response_max"
DATA = "data/sample.csv"
SCRIPT = "scripts/analyze_sample.py"
COLUMN = "response"
#: The end of the sentence that the page quotes before the number.
QUOTED_WORDS = 4
_VCLAIM = re.compile(r"\\vclaim\{(\w+)\}")


def claim_value(root: Path, claim_id: str = CLAIM) -> str | None:
    """What the claims file in *root* registers for *claim_id*."""
    try:
        claims = json.loads((root / "claims.json").read_text("utf-8"))["claims"]
        return next(c["claim_value"] for c in claims if c["claim_id"] == claim_id)
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None


def _words_before(root: Path, claims: dict) -> str:
    """The last words before the number, in the line of the paper that states it."""
    claim = claims[CLAIM]
    lines = (root / claim["file_path"]).read_text("utf-8").splitlines()
    before, _after = lines[claim["line_number"] - 1].split(rf"\vclaim{{{CLAIM}}}")
    before = _VCLAIM.sub(lambda match: claims[match.group(1)]["claim_value"], before)
    return " ".join(before.split()[-QUOTED_WORDS:])


def _takes_the_highest(root: Path) -> bool:
    """The page says in words what the script does with the table."""
    return f"{COLUMN}.max()" in (root / SCRIPT).read_text("utf-8")


def _unchanged(root: Path) -> bool:
    """Whether every file that the run recorded still has its recorded hash."""
    report = json.loads((root / "evidence-report.json").read_text("utf-8"))
    recorded = {}
    for graph in report["graphs"].values():
        for node in graph["nodes"]:
            if node["kind"] in ("input", "output"):
                recorded[node["label"]] = node["hash"]
            elif node.get("script"):
                recorded[node["script"]["file"]] = node["script"]["hash"]
    return {DATA, SCRIPT} <= recorded.keys() and all(
        hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
        for name, digest in recorded.items()
    )


def read_story(root: Path) -> dict | None:
    """The number, the words before it and the table, or None if they differ."""
    try:
        document = json.loads((root / "claims.json").read_text("utf-8"))
        claims = {claim["claim_id"]: claim for claim in document["claims"]}
        with (root / DATA).open(encoding="utf-8", newline="") as stream:
            values = [row[COLUMN] for row in csv.DictReader(stream)]
        number, highest = claims[CLAIM]["claim_value"], max(values, key=float)
        if float(number) != float(highest) or not (
            _takes_the_highest(root) and _unchanged(root)
        ):
            logger.error("the example paper no longer matches its data")
            return None
        top = max(map(float, values))
        return {
            "number": number,
            "before": _words_before(root, claims),
            "cells": [
                {
                    "text": value,
                    "source": value == highest,
                    # the same value as a dot of the small figure (200 x 96)
                    "x": round(10 + 180 * index / (len(values) - 1), 1),
                    "y": round(88 - 80 * float(value) / top, 1),
                }
                for index, value in enumerate(values)
            ],
        }
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        logger.exception("the example paper cannot be read")
        return None


@lru_cache(maxsize=1)
def _shipped() -> dict | None:
    """:func:`read_story` of the shipped example, which a running Hub keeps."""
    return read_story(EXAMPLE)


def _example_url(number: str) -> str | None:
    """The public example in the reader, while it states this very number."""
    from apps.infra.public_app.views.guided_demo import visible_showcase
    from apps.workspace.live_paper_app.public import canonical_url

    showcase = visible_showcase()
    if showcase is None:
        return None
    _project, owner, slug, _root, bundle = showcase
    if claim_value(bundle) != number:
        return None
    return f"{canonical_url(owner, slug)}#claim-{CLAIM}"


def landing_story() -> dict | None:
    """What the template needs, or None while the page stands as before."""
    if not settings.LANDING_STORY_ENABLED:
        return None
    story = _shipped()
    if story is None:
        return None
    return {**story, "example_url": _example_url(story["number"])}


# EOF
