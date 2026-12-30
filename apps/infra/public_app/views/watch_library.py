"""The watch page: a grid of SciTeX pieces, and one page to watch each.

A page beside /demos/ instead of a longer /demos/: that one is on production
too, and its cards are written by hand. Only the development site has this one.
"""

from __future__ import annotations

import json

from django.conf import settings
from django.http import Http404
from django.shortcuts import render
from django.utils.translation import get_language
from django.views.decorators.http import require_safe

from apps.user_content import render_user_markdown
from config import branding

from .. import watch_library as library
from .demo_video_languages import (
    default_captions,
    default_language,
    initial_src,
    languages_for,
)

SPEEDS = (1, 1.5, 2, 4, 8)


def is_open() -> bool:
    """Only a site that says it is the development site; anything missing is shut."""
    return (
        getattr(settings, "WATCH_PAGE_OPEN", False) is True
        and getattr(settings, "SCITEX_ENV", None) == branding.ENV_DEVELOPMENT
    )


def _site_language() -> str:
    return (get_language() or "en").split("-")[0]


def _card(piece: dict, categories: dict, language: str) -> dict:
    """A piece with its words in the language of the page."""
    category = categories[piece["category"]]
    if isinstance(category, dict):
        category = library.in_language(category, language)
    return {
        **piece,
        "title": library.in_language(piece["title"], language),
        "description": library.in_language(piece["description"], language),
        "category_label": category,
        "older": library.is_older(piece.get("shows", "")),
    }


@require_safe
def watch_grid(request):
    """Every piece as a large picture; ``?category=`` keeps one category."""
    if not is_open():
        raise Http404
    language = _site_language()
    pieces, problems, categories = library.load()
    cards = [_card(piece, categories, language) for piece in pieces]
    chosen = request.GET.get("category", "")
    filters = {}
    for card in cards:
        entry = filters.setdefault(
            card["category"], {"label": card["category_label"], "count": 0}
        )
        entry["count"] += 1
    if chosen and chosen not in filters:
        raise Http404
    return render(
        request,
        "public_app/pages/watch_grid.html",
        {
            "cards": [c for c in cards if chosen in ("", c["category"])],
            "filters": filters,
            "chosen": chosen,
            "chosen_filter": filters.get(chosen),
            "total": len(cards),
            "problems": problems,
            "page_version": library.PAGE_VERSION,
        },
    )


def _video_context(piece: dict, language: str) -> dict:
    renditions = languages_for(piece["video"])
    return {
        "renditions": renditions,
        "renditions_json": json.dumps(renditions, ensure_ascii=False),
        "start_language": default_language(renditions, language),
        "start_captions": default_captions(renditions, language),
        "start_file": initial_src(renditions, language),
        "speeds": SPEEDS,
    }


@require_safe
def watch_piece(request, piece_id):
    """One piece, with the next ones beside it."""
    if not is_open():
        raise Http404
    language = _site_language()
    pieces, _problems, categories = library.load()
    piece = next((item for item in pieces if item["id"] == piece_id), None)
    if piece is None:
        raise Http404
    context = {
        "page_version": library.PAGE_VERSION,
        "piece": _card(piece, categories, language),
        "following": [
            _card(item, categories, language)
            for item in library.next_pieces(pieces, piece_id)
        ],
    }
    if piece["kind"] == "video":
        context.update(_video_context(piece, language))
    elif piece["kind"] == "picture":
        context["picture_file"] = library.in_language(piece["shown"], language)
    else:
        texts = piece["texts"]
        path = texts.get(language) or texts.get("en") or next(iter(texts.values()))
        context["article"] = render_user_markdown(path.read_text(encoding="utf-8"))
    return render(request, "public_app/pages/watch_piece.html", context)


# EOF
