"""The story on the first page: one number of the example paper and its data.

"Under lamp B they were on average 6.9 mm taller": the number, the sentence and
the heights are read from the files of the example paper that ships with the Hub
(``project_app/showcase_payload``, the project behind ``/demo/``) and compared
again here: the difference is computed from the table once more, and the files of
the run must still have the hashes that it recorded. When anything differs there
is no story, and the page stands as it did before.

``settings.LANDING_STORY`` switches it on and names its order: "why-first" (why, the
labyrinth, the evidence, the tools, where it runs) or "labyrinth".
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
from django.utils.translation import get_language, pgettext

logger = logging.getLogger("scitex")

EXAMPLE = Path(__file__).resolve().parents[2] / "project_app/showcase_payload"
CLAIM = "seedling_difference"
DATA = "scripts/make_seedlings_out/data/seedlings.csv"
SCRIPT = "scripts/compare_seedlings.py"
GROUP, VALUE = "lamp", "height_mm"
#: What the page says in words, as the script writes it.
COMPUTED = "np.mean(height_b) - np.mean(height_a)"
#: So many heights of each group stand on the page before the dots.
SHOWN = 4
#: The small figure: its height, and the heights in mm at its lower and upper end.
FIGURE, LOW, HIGH = 96, 25, 76


def claim_value(root: Path, claim_id: str = CLAIM) -> str | None:
    """What the claims file in *root* registers for *claim_id*."""
    try:
        claims = json.loads((root / "claims.json").read_text("utf-8"))["claims"]
        return next(c["claim_value"] for c in claims if c["claim_id"] == claim_id)
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None


def _quote(root: Path, claims: dict) -> dict:
    """The words around the number, in the line of the paper that states it."""
    claim = claims[CLAIM]
    line = (
        (root / claim["file_path"])
        .read_text("utf-8")
        .splitlines()[claim["line_number"] - 1]
    )
    found = re.search(rf"(\w+ \w+) \\vclaim\{{{CLAIM}\}}~(\w+) (\w+)", line)
    return dict(zip(("before", "unit", "after"), found.groups(), strict=True))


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


def _at(height: float) -> float:
    """Where a height stands in the small figure."""
    return round(FIGURE - FIGURE * (height - LOW) / (HIGH - LOW), 1)


def _group(name: str, texts: list[str], middle: int) -> dict:
    heights = [float(text) for text in texts]
    mean = sum(heights) / len(heights)
    step = 48 / (len(heights) - 1)
    return {
        "name": name,
        "first": texts[:SHOWN],
        "count": len(texts),
        "mean": mean,
        "mean_text": f"{mean:.1f}",
        "mean_y": _at(mean),
        "line": [middle - 28, middle + 28],
        "dots": [
            {"x": round(middle - 24 + step * i, 1), "y": _at(height)}
            for i, height in enumerate(heights)
        ],
    }


def _plants(a: dict, b: dict) -> dict:
    """The tops of the two drawn plants: one unit of the drawing is one mm."""
    ground = 80
    return {
        "a": round(ground - a["mean"], 1),
        "b": round(ground - b["mean"], 1),
        "ground": ground,
    }


def read_story(root: Path) -> dict | None:
    """The number, its sentence and the two groups, or None if they differ."""
    try:
        document = json.loads((root / "claims.json").read_text("utf-8"))
        claims = {claim["claim_id"]: claim for claim in document["claims"]}
        with (root / DATA).open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        a, b = (
            _group(name, [row[VALUE] for row in rows if row[GROUP] == name], middle)
            for name, middle in (("A", 52), ("B", 148))
        )
        number = claims[CLAIM]["claim_value"]
        same = number == f"{b['mean'] - a['mean']:.1f}"
        # the page shows the calculation with the rounded means: it must work out
        shown = f"{float(b['mean_text']) - float(a['mean_text']):.1f}" == number
        script = (root / SCRIPT).read_text("utf-8")
        if not (same and shown and COMPUTED in script and _unchanged(root)):
            logger.error("the example paper no longer matches its data")
            return None
        return {
            "number": number,
            **_quote(root, claims),
            "a": a,
            "b": b,
            "groups": [a, b],
            "plants": _plants(a, b),
        }
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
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


def _household() -> dict:
    """One receipt, and the line of the household account that it makes."""
    where = "first page story"
    food = [
        (pgettext(where, "Milk"), 238),
        (pgettext(where, "Bread"), 312),
        (pgettext(where, "Eggs"), 298),
        (pgettext(where, "Apples"), 432),
    ]
    account = [
        (pgettext(where, "Food"), sum(price for _name, price in food)),
        (pgettext(where, "Books"), 2450),
        (pgettext(where, "Train"), 860),
    ]
    yen = (get_language() or "").startswith("ja")

    def lines(entries):
        return [
            {"name": name, "price": f"¥{price:,}" if yen else f"${price / 100:,.2f}"}
            for name, price in entries
        ]

    return {"receipt": lines(food), "account": lines(account)}


def _film() -> dict:
    """The film in the language of the page, if this deployment has one."""
    language = "ja" if (get_language() or "").startswith("ja") else "en"
    return {
        "film": settings.LANDING_FILMS[language],
        "film_language": language,
        "film_voice": settings.LANDING_FILM_VOICE,
    }


def landing_story() -> dict | None:
    """What the template needs, or None while the page stands as before."""
    if not settings.LANDING_STORY:
        return None
    story = _shipped()
    if story is None:
        return None
    return {
        **story,
        **_film(),
        "household": _household(),
        # the policy that says it is the one of the "v2" pages
        "says_where_data_are": settings.LEGAL_PAGES_V2_ENABLED,
        "why_first": settings.LANDING_STORY == "why-first",
        "example_url": _example_url(story["number"]),
    }


# EOF
