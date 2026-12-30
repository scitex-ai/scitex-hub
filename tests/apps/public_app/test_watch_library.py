"""The watch page: every SciTeX piece in one grid, on the development site only."""

import json

import pytest
from django.http import Http404
from django.test import Client, RequestFactory, override_settings

from apps.infra.public_app import watch_library
from apps.infra.public_app.views import watch_library as watch_library_view
from config import branding

pytestmark = pytest.mark.django_db

GRID = "/demos/library/"
DEMO = "/demos/library/guide-draft-in-writer/"


@pytest.fixture
def media(tmp_path, settings):
    """A media folder with one piece of every kind, on a development site."""
    folder = tmp_path / "videos" / "watch"
    folder.mkdir(parents=True)
    for name in ("film.en.mp4", "film.ja.mp4", "film.jpg", "map.png"):
        (folder / name).write_bytes(b"x")
    (folder / "story.md").write_text("# Hello\n\n<script>bad()</script>\n\nSome words.")
    settings.MEDIA_ROOT = str(tmp_path)
    settings.SCITEX_ENV = branding.ENV_DEVELOPMENT
    settings.WATCH_PAGE_OPEN = True
    settings.ALLOWED_HOSTS = ["testserver"]
    write(folder, PIECES)
    return folder


PIECES = [
    {
        "id": "film",
        "kind": "video",
        "title": {"en": "A short film", "ja": "短い映像"},
        "category": "stories",
        "length": "1:20",
        "file": {"en": "film.en.mp4", "ja": "film.ja.mp4"},
        "picture": "film.jpg",
        "shows": "thing 1.0",
        "made": "2026-11-03",
    },
    {"id": "map", "kind": "picture", "title": "A map", "category": "pictures",
     "file": "map.png"},
    {"id": "story", "kind": "article", "title": "A story", "category": "stories",
     "file": "story.md"},
]


def write(folder, pieces):
    listing = {"categories": {"nature": {"en": "Nature", "ja": "自然"}}, "pieces": pieces}
    (folder / "pieces.json").write_text(json.dumps(listing), encoding="utf-8")


def page(address, language="en"):
    client = Client()
    client.cookies["django_language"] = language  # what the footer switch sets
    return client.get(address)


def text(address, language="en"):
    return page(address, language).content.decode()


@pytest.mark.parametrize("address", [GRID, DEMO])
@pytest.mark.parametrize("env", [branding.ENV_PRODUCTION, branding.ENV_STAGING])
def test_other_sites_answer_not_found(media, env, address):
    with override_settings(SCITEX_ENV=env):
        assert page(address).status_code == 404


@pytest.mark.parametrize("address", [GRID, DEMO])
def test_the_development_site_shows_it(media, address):
    assert page(address).status_code == 200


@pytest.mark.parametrize("address", [GRID, DEMO])
def test_a_site_without_the_setting_answers_not_found(media, settings, address):
    del settings.WATCH_PAGE_OPEN
    assert page(address).status_code == 404


# Without SCITEX_ENV no page of the site can be drawn, not even "not found":
# so the views are asked directly.
@pytest.mark.parametrize("missing", ["SCITEX_ENV", "WATCH_PAGE_OPEN"])
@pytest.mark.parametrize(
    "view, words",
    [
        (watch_library_view.watch_grid, {}),
        (watch_library_view.watch_piece, {"piece_id": "film"}),
    ],
)
def test_without_either_setting_the_views_refuse(media, settings, missing, view, words):
    delattr(settings, missing)
    with pytest.raises(Http404):
        view(RequestFactory().get(GRID), **words)


@pytest.mark.parametrize(
    "value, opens",
    [
        ("development", True),
        ("dev", True),
        (None, False),
        ("", False),
        ("developmnet", False),
        ("prod", False),
        ("staging", False),
    ],
)
def test_only_a_named_development_environment_opens_it(value, opens):
    assert branding.names_env(value, branding.ENV_DEVELOPMENT) is opens


def test_the_demos_page_links_to_it_on_the_development_site(media):
    assert f"href=\"{GRID}\"" in text("/demos/")


def test_the_demos_page_does_not_link_to_it_on_production(media):
    with override_settings(SCITEX_ENV=branding.ENV_PRODUCTION):
        assert GRID not in text("/demos/")


def test_every_existing_demo_is_in_the_grid(media):
    from apps.infra.public_app.views.pages_data import VIDEO_CATALOG

    html = text(GRID)
    assert [key for key in VIDEO_CATALOG if f"{GRID}{key}/" not in html] == []


def test_added_pieces_come_first(media):
    pieces, *_ = watch_library.load()
    assert [piece["id"] for piece in pieces[:3]] == ["film", "map", "story"]


def test_a_card_shows_title_category_and_length(media):
    html = text(GRID)
    assert all(word in html for word in ("A short film", "Stories", "1:20"))


def test_titles_follow_the_language(media):
    assert "短い映像" in text(GRID, "ja")


def test_the_page_itself_is_japanese_too(media):
    assert "すべて" in text(GRID, "ja")


def test_the_category_filter_keeps_only_that_category(media):
    html = text(GRID + "?category=pictures")
    assert (f"{GRID}map/" in html, f"{GRID}film/" in html) == (True, False)


def test_the_list_can_bring_its_own_category(media):
    write(media, [{**PIECES[1], "category": "nature"}])
    assert "自然" in text(GRID + "?category=nature", "ja")


def test_an_unknown_category_is_not_found(media):
    assert page(GRID + "?category=nothing").status_code == 404


def test_the_video_starts_in_the_visitors_language(media):
    assert "<source src=\"/media/videos/watch/film.ja.mp4\"" in text(GRID + "film/", "ja")


def test_the_next_pieces_start_with_the_same_category(media):
    pieces, *_ = watch_library.load()
    following = watch_library.next_pieces(pieces, "film")
    assert [piece["id"] for piece in following[:3]] == [
        "story",
        "clew-concept-clip",
        "map",
    ]


def test_a_picture_is_shown_as_a_picture(media):
    assert "src=\"/media/videos/watch/map.png\"" in text(GRID + "map/")


def test_an_article_is_shown_without_its_scripts(media):
    html = text(GRID + "story/")
    assert ("Some words." in html, "bad()" in html) == (True, False)


def test_an_unknown_piece_is_not_found(media):
    assert page(GRID + "nothing/").status_code == 404


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"file": "missing.mp4"}, "missing.mp4"),
        ({"file": "../../secret.mp4"}, "secret.mp4"),
        ({"kind": "song"}, "kind"),
        ({"title": ""}, "title"),
        ({"id": "not a name"}, "id"),
        ({"category": "nowhere"}, "category"),
        ({"id": "map"}, "twice"),
    ],
)
def test_a_wrong_entry_is_named_and_the_others_stay(media, change, reason):
    write(media, [PIECES[1], {**PIECES[0], **change}])
    pieces, problems, _ = watch_library.load()
    assert (pieces[0]["id"], len(problems), reason in problems[0]) == ("map", 1, True)


@pytest.mark.parametrize("name", ["page.html", "drawing.svg", "page.xhtml", "map.png.html"])
@pytest.mark.parametrize("field", ["file", "picture"])
@pytest.mark.parametrize("piece", PIECES, ids=lambda piece: piece["kind"])
def test_a_file_that_can_run_a_script_is_never_linked(media, piece, field, name):
    (media / name).write_text("<script>bad()</script>", encoding="utf-8")
    write(media, [{**piece, field: name}])
    html = text(GRID)
    assert (len(watch_library.load()[1]), f"/media/videos/watch/{name}" in html) == (1, False)


def test_captions_must_be_a_caption_file(media):
    (media / "words.html").write_text("x", encoding="utf-8")
    write(media, [{**PIECES[0], "captions": {"en": "words.html"}}])
    assert "words.html" in watch_library.load()[1][0]


def test_an_ending_in_capitals_is_fine(media):
    (media / "MAP.PNG").write_bytes(b"x")
    write(media, [{**PIECES[1], "file": "MAP.PNG"}])
    assert watch_library.load()[1] == []


def test_a_broken_list_is_said_on_the_page(media):
    (media / "pieces.json").write_text("[{", encoding="utf-8")
    assert "pieces.json" in text(GRID)


def test_without_a_list_the_demos_are_shown(media):
    (media / "pieces.json").unlink()
    pieces, problems, _ = watch_library.load()
    assert (len(pieces) > 5, problems) == (True, [])


def version_line(language):
    mark = {"en": " · ", "ja": "・"}[language]
    return mark.join(watch_library.PAGE_VERSION[key] for key in ("version", "date"))


@pytest.mark.parametrize("address", [GRID, DEMO])
@pytest.mark.parametrize("language", ["en", "ja"])
def test_the_page_shows_its_own_version(media, address, language):
    assert version_line(language) in text(address, language)


@pytest.mark.parametrize("address", [GRID, GRID + "film/"])
def test_a_piece_says_what_it_shows_and_when_it_was_made(media, address):
    html = text(address)
    assert ("thing 1.0" in html, "made 2026-11-03" in html) == (True, True)


def test_the_date_is_japanese_too(media):
    assert "2026-11-03 作成" in text(GRID, "ja")


@pytest.mark.parametrize("address", [GRID + "?category=pictures", GRID + "map/"])
def test_a_piece_without_them_shows_no_empty_label(media, address):
    write(media, [PIECES[1]])
    html = text(address)
    shown = html.split('class="watch-next"')[0] if address.endswith("map/") else html
    assert ("watch-made" in shown, "made " in shown) == (False, False)


def test_a_demo_says_the_version_in_its_title_and_the_date_of_the_list(media):
    html = text(GRID + "figrecipe/")
    assert ("figrecipe 0.14.0" in html, "made 2026-01-22" in html) == (True, True)


@pytest.mark.parametrize(
    "shows, current, older",
    [
        ("thing 1.0", "2.3.1", True),
        ("thing v1.9", "1.10", True),
        ("thing 2.3.1", "2.3.1", False),
        ("thing 3.0", "2.3.1", False),
        ("thing 1.0", "", False),
        ("thing 1.0", "not a version", False),
        ("a film", "2.3.1", False),
        ("", "2.3.1", False),
    ],
)
def test_older_is_said_only_when_it_can_be_told(monkeypatch, shows, current, older):
    monkeypatch.setattr(watch_library, "current_version", lambda name: current)
    assert watch_library.is_older(shows) is older


def test_a_package_that_is_not_here_has_no_current_version():
    assert watch_library.current_version("no-such-package-anywhere") == ""


def test_the_hub_knows_its_own_version(settings):
    settings.SCITEX_HUB_VERSION = "9.9.9"
    assert watch_library.current_version("SciTeX Hub") == "9.9.9"


@pytest.mark.parametrize("current, marked", [("2.0", True), ("", False)])
def test_an_older_piece_is_marked_on_the_card(media, monkeypatch, current, marked):
    monkeypatch.setattr(watch_library, "current_version", lambda name: current)
    assert ("older version" in text(GRID + "?category=stories")) is marked


def test_the_mark_is_japanese_too(media, monkeypatch):
    monkeypatch.setattr(watch_library, "current_version", lambda name: "2.0")
    assert "旧バージョン" in text(GRID, "ja")


def count(number):
    return f'<span class="watch-count">{number}</span>'


def test_every_filter_button_says_how_many_it_holds(media):
    pieces, *_ = watch_library.load()
    stories = sum(piece["category"] == "stories" for piece in pieces)
    html = text(GRID)
    assert (f"All {count(len(pieces))}" in html, f"Stories {count(stories)}" in html) == (
        True,
        True,
    )


@pytest.mark.parametrize(
    "language, line", [("en", "Pictures: 1 of {}"), ("ja", "画像: 1 件（全 {} 件）")]
)
def test_a_chosen_category_says_how_many_of_all_are_shown(media, language, line):
    pieces, *_ = watch_library.load()
    assert line.format(len(pieces)) in text(GRID + "?category=pictures", language)


def test_without_a_chosen_category_no_such_line_is_shown(media):
    assert "watch-shown" not in text(GRID)
