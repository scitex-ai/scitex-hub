"""The pieces on the watch page (/demos/library/, development site only).

Two sources, one order: the pieces somebody added, then the demo videos that
/demos/ already shows. Adding a piece needs no release and no restart: copy its
files into ``MEDIA_ROOT/videos/watch/`` and add one entry to ``pieces.json``
there. The form of an entry is in docs/ops/watch-page.md.

An entry that cannot be shown is left out and named, so one mistake never
takes the page away.
"""

from __future__ import annotations

import json
import re
from importlib import metadata
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.utils.translation import pgettext_lazy
from packaging.version import InvalidVersion, Version

from apps.infra.platform_app.services.paths import resolve_within

FOLDER = "videos/watch"
LIST_NAME = "pieces.json"
KINDS = ("video", "picture", "article")
# What may be linked, by file name ending. The media folder is served from the
# site's own address, so a page or an SVG with a script in it would run there.
PICTURE_ENDINGS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif")
ENDINGS = {
    "video": (".mp4",),
    "picture": PICTURE_ENDINGS,
    "article": (".md",),
}
CAPTION_ENDINGS = (".vtt",)
# Plain words such as "Articles" are also names of apps and folders elsewhere on the site:
# with their own context the Japanese of this page cannot change another page.
WORDS_OF = "watch page"
CATEGORIES = {
    "guides": pgettext_lazy(WORDS_OF, "Guides"),
    "stories": pgettext_lazy(WORDS_OF, "Stories"),
    "ai-agents": pgettext_lazy(WORDS_OF, "AI agents"),
    "hub": pgettext_lazy(WORDS_OF, "SciTeX Hub"),
    "python": pgettext_lazy(WORDS_OF, "Python packages"),
    "pictures": pgettext_lazy(WORDS_OF, "Pictures"),
    "articles": pgettext_lazy(WORDS_OF, "Articles"),
}
DEMOS_PATH = Path(__file__).parent / "data" / "watch_demos.json"
NEXT_LIMIT = 12
# The version of the page itself, shown on it. Raise it with every change.
PAGE_VERSION = {"version": "v02", "date": "2026-12-31"}
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# "figrecipe 0.14.0", "SciTeX Hub v0.11.5": a name, then its version.
_SHOWN = re.compile(r"(.+?)\s+v?(\d[\w.]*)")


class PieceError(ValueError):
    """Why one entry cannot be shown."""


def per_language(value) -> dict:
    """``{"en": ..., "ja": ...}`` as written; one plain value counts as English."""
    if isinstance(value, dict):
        return {key: str(item) for key, item in value.items() if item}
    return {"en": str(value)} if value else {}


def in_language(value, language: str) -> str:
    """The text for *language*, else the English one, else any."""
    words = per_language(value)
    return words.get(language) or words.get("en") or next(iter(words.values()), "")


def current_version(name: str) -> str:
    """The version of *name* this site runs, or "" when it cannot be told."""
    if name.lower() == "scitex hub":
        return str(getattr(settings, "SCITEX_HUB_VERSION", "") or "")
    try:
        return metadata.version(name)
    except (metadata.PackageNotFoundError, ValueError):
        return ""


def is_older(shows: str) -> bool:
    """Whether a piece shows a version before the one this site runs.

    False whenever that cannot be told: no mark is better than a wrong one.
    """
    match = _SHOWN.fullmatch(str(shows).strip())
    if not match:
        return False
    try:
        current = current_version(match[1].strip())
        return bool(current) and Version(match[2]) < Version(current)
    except InvalidVersion:
        return False


def _address(name: str, root: Path, endings: tuple[str, ...]) -> str:
    """The web address of one file of the folder: there, and of an allowed kind."""
    if not name.lower().endswith(endings):
        raise PieceError(f"the file {name} must end in: {', '.join(endings)}")
    target = resolve_within(root, name)
    if target is None or not target.is_file():
        raise PieceError(f"the file {name} is not in {FOLDER}")
    return f"{settings.MEDIA_URL}{FOLDER}/{quote(name)}"


def _check(entry, categories: dict) -> None:
    if not isinstance(entry, dict):
        raise PieceError("it is not an entry in {...}")
    if not _ID.fullmatch(str(entry.get("id", ""))):
        raise PieceError("id must be letters, digits, dots and hyphens")
    if entry.get("kind") not in KINDS:
        raise PieceError(f"kind must be one of: {', '.join(KINDS)}")
    if not per_language(entry.get("title")):
        raise PieceError("title is missing")
    if str(entry.get("category")) not in categories:
        raise PieceError(f"category must be one of: {', '.join(categories)}")
    if not per_language(entry.get("file")):
        raise PieceError("file is missing")


def _added(entry, root: Path, categories: dict) -> dict:
    """One entry of the list, checked, in the form the pages use."""
    _check(entry, categories)
    files = per_language(entry["file"])
    endings = ENDINGS[entry["kind"]]
    addresses = {key: _address(name, root, endings) for key, name in files.items()}
    piece = {
        key: entry.get(key, "")
        for key in ("id", "kind", "title", "category", "length", "description")
    }
    piece["shows"] = str(entry.get("shows") or "")
    piece["made"] = str(entry.get("made") or "")
    picture = entry.get("picture")
    piece["picture"] = (
        _address(str(picture), root, PICTURE_ENDINGS) if picture else ""
    )
    if piece["kind"] == "picture":
        piece["picture"] = piece["picture"] or in_language(addresses, "en")
        piece["shown"] = addresses
    elif piece["kind"] == "article":
        piece["texts"] = {key: root / name for key, name in files.items()}
    else:
        captions = {
            key: _address(name, root, CAPTION_ENDINGS)
            for key, name in per_language(entry.get("captions")).items()
        }
        piece["speed"] = 1
        piece["video"] = {
            "renditions": [
                {"language": key, "url": url, "captions": captions.get(key, "")}
                for key, url in addresses.items()
            ]
        }
    return piece


def _demos() -> list[dict]:
    """The videos of /demos/, with the length and category its cards show."""
    from .views.pages_data import VIDEO_CATALOG

    details = json.loads(DEMOS_PATH.read_text(encoding="utf-8"))
    return [
        {
            "id": key,
            "kind": "video",
            "title": {"en": VIDEO_CATALOG[key]["title"], "ja": detail["ja"]},
            "category": detail["category"],
            "length": detail["length"],
            "shows": detail.get("shows", ""),
            "made": detail.get("made") or VIDEO_CATALOG[key].get("date", ""),
            "description": {
                "en": VIDEO_CATALOG[key]["description"],
                "ja": detail["about_ja"],
            },
            "picture": detail.get("picture") or VIDEO_CATALOG[key]["thumbnail"],
            "speed": VIDEO_CATALOG[key].get("playback_rate", 4),
            "video": VIDEO_CATALOG[key],
        }
        for key, detail in details.items()
    ]


def _read_list(root: Path) -> dict:
    path = root / LIST_NAME
    if not path.is_file():
        return {}
    listing = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(listing, dict) or not isinstance(listing.get("pieces"), list):
        raise ValueError('it must be {"pieces": [...]}')
    if not isinstance(listing.get("categories", {}), dict):
        raise ValueError("categories must be {...}")
    return listing


def load() -> tuple[list[dict], list[str], dict]:
    """The pieces in order, what could not be shown and why, and the categories."""
    root = Path(settings.MEDIA_ROOT) / FOLDER
    demos, added, problems = _demos(), [], []
    try:
        listing = _read_list(root)
    except (OSError, ValueError) as error:
        listing = {}
        problems.append(f"{LIST_NAME}: {error}")
    categories = {**CATEGORIES, **listing.get("categories", {})}
    taken = {demo["id"] for demo in demos}
    for number, entry in enumerate(listing.get("pieces", []), start=1):
        name = entry.get("id") if isinstance(entry, dict) else entry
        try:
            piece = _added(entry, root, categories)
            if piece["id"] in taken:
                raise PieceError("this id is used twice")
        except PieceError as error:
            problems.append(f"{LIST_NAME}, entry {number} ({name}): {error}")
            continue
        taken.add(piece["id"])
        added.append(piece)
    return added + demos, problems, categories


def next_pieces(pieces: list[dict], current: str) -> list[dict]:
    """What to offer beside *current*: its category first, then the rest."""
    position = [piece["id"] for piece in pieces].index(current)
    others = pieces[position + 1 :] + pieces[:position]
    category = pieces[position]["category"]
    others.sort(key=lambda piece: piece["category"] != category)
    return others[:NEXT_LIMIT]


# EOF
