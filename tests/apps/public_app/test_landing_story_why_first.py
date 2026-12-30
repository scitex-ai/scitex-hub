"""The story of the first page in the order "why-first" (``LANDING_STORY``)."""

from __future__ import annotations

import html
import re
from pathlib import Path

import pytest
from django.test import Client

pytestmark = pytest.mark.django_db


@pytest.fixture(name="why_first", autouse=True)
def _why_first(settings):
    settings.LANDING_STORY = "why-first"
    settings.LANDING_FILMS = {"ja": "", "en": ""}


def _landing(language="en") -> str:
    client = Client()
    client.cookies["django_language"] = language
    return client.get("/landing/").content.decode()


def _story(language="en") -> str:
    page = _landing(language)
    return page.split("data-landing-story>", 1)[1].split('class="landing-v2-hero"')[0]


def _text(markup: str) -> str:
    markup = re.sub(r"<svg.*?</svg>", "", markup, flags=re.S)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup)))


@pytest.mark.parametrize("language", ["en", "ja"])
def test_where_the_data_are_is_said_in_the_words_of_the_policy(settings, language):
    # Arrange
    settings.LEGAL_PAGES_V2_ENABLED = True
    folder = Path(__file__).resolve().parents[3] / "apps/infra/public_app/templates"
    policy = folder / f"public_app/legal/v2/privacy_{language}.md"
    # Act
    said = _text(_story(language).split('class="story__data">', 1)[1].split("</p>")[0])
    # Assert
    assert said.strip() in policy.read_text()


def test_nothing_is_said_of_the_data_while_the_policy_does_not_say_it(settings):
    # Arrange
    settings.LEGAL_PAGES_V2_ENABLED = False
    # Act
    story = _story()
    # Assert
    assert "story__data" not in story


@pytest.mark.parametrize("word", ["反証", "falsif"])
@pytest.mark.parametrize("language", ["en", "ja"])
def test_it_needs_no_word_of_philosophy(word, language):
    # Arrange
    story = _story(language)
    # Act
    text = _text(story).lower()
    # Assert
    assert word not in text


def test_the_parts_come_in_their_order():
    # Arrange
    names = ("title", "why", "clew", "forward", "real", "cloth", "open", "start")
    # Act
    found = re.findall(r'<h[12][^>]* id="landing-story-(\w+)"', _story())
    # Assert
    assert found == list(names)


@pytest.mark.parametrize(
    "language, words",
    [
        ("en", "AI accelerates discovery. SciTeX accelerates verification."),
        ("ja", "AI accelerates discovery. SciTeX accelerates verification."),
        ("en", "Open-source Ecosystem for Scientific Research"),
        ("ja", "科学研究のためのオープンソース・エコシステム"),
        ("ja", "元のデータから、主張の直前の数字や図まで。"),
        ("ja", "その先の、主張と解釈。"),
        ("ja", "機械的に"),
        ("ja", "進むときに、記録する。 Record forward."),
        ("ja", "戻るときに、確かめる。 Verify backward."),
        ("en", "RECORD FORWARD"),
        ("en", "beta"),
    ],
)
def test_it_says(language, words):
    # Arrange
    story = _story(language)
    # Act
    text = _text(story)
    # Assert
    assert words in text


@pytest.mark.parametrize("word", ["決定論", "決定的", "Deterministic", "deterministic"])
@pytest.mark.parametrize("language", ["en", "ja"])
def test_the_points_say_mechanically(word, language):
    # Arrange
    page = _landing(language)
    # Act
    points = page.split('landing-v2-role-list">', 1)[1].split("</ul>")[0]
    # Assert
    assert word not in _text(_story(language)) + points


@pytest.mark.parametrize("word", ["prove", "guarantee", "証明", "保証", "必ず", "正しい結果"])
@pytest.mark.parametrize("language", ["en", "ja"])
def test_it_promises_no_right_results(word, language):
    # Arrange
    story = _story(language)
    # Act
    text = _text(story).lower()
    # Assert
    assert word not in text


@pytest.mark.parametrize(
    "mark", ['id="provenance"', "<h1", 'id="cta-start-free"', 'id="pricing"', "<video"]
)
def test_what_the_page_had_stands_once(settings, mark):
    # Arrange
    now = _landing().count(mark)
    settings.LANDING_STORY = ""
    # Act
    before = _landing().count(mark)
    # Assert
    assert now == before


def test_the_longer_part_about_clew_is_folded():
    # Arrange
    page = _landing()
    # Act
    folded = page.split('<details class="landing-story-more">', 1)[1].split("</details>")[0]
    # Assert
    assert "landing-v2-clew-figure" in folded


@pytest.mark.parametrize("language", ["en", "ja"])
def test_the_receipt_makes_the_line_of_the_account(language):
    # Arrange
    story = _story(language)
    slip = story.split('story__slip">', 1)[1].split("</div>")[0]
    # Act
    prices = [
        float(re.sub(r"[^\d.]", "", price))
        for price in re.findall(r"<span>([^<]+)</span>", slip)
    ]
    line = re.search(r'story__checked">.*?<span>([^<]+)</span>', story, re.S).group(1)
    # Assert
    assert sum(prices) == pytest.approx(float(re.sub(r"[^\d.]", "", line)))


def test_every_place_it_leads_to_answers():
    # Arrange
    client = Client()
    links = set(re.findall(r'<a [^>]*href="(/[^"#]*)"', _story()))
    # Act
    answers = {link: client.get(link).status_code for link in links}
    # Assert
    assert answers and set(answers.values()) == {200}


# --- the film ----------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ja"])
def test_without_a_film_there_is_no_place_for_one(language):
    # Arrange
    client = Client()
    client.cookies["django_language"] = language
    # Act
    page = client.get("/landing/").content.decode()
    # Assert
    assert "story-film" not in page


def test_the_film_has_its_poster_and_its_captions(settings):
    # Arrange
    settings.LANDING_FILMS = {"ja": "/media/videos/a.ja", "en": ""}
    # Act
    film = _story("ja").split("data-story-film>", 1)[1].split("</figure>")[0]
    # Assert
    assert re.findall(r'(?:poster|src)="([^"]+)"', film) == [
        "/media/videos/a.ja.jpg",
        "/media/videos/a.ja.mp4",
        "/media/videos/a.ja.vtt",
    ]


@pytest.mark.parametrize(
    "voice, words, file",
    [(False, "最初から見る", None), (True, "音声つきで見る", "/media/videos/a.ja.voice.mp4")],
)
def test_the_button_promises_sound_only_when_there_is_a_voice(
    settings, voice, words, file
):
    # Arrange
    settings.LANDING_FILMS = {"ja": "/media/videos/a.ja", "en": ""}
    settings.LANDING_FILM_VOICE = voice
    # Act
    button = _story("ja").split("data-story-film-play", 1)[1].split("</button>")[0]
    named = re.search(r'data-voice="([^"]+)"', button)
    # Assert
    assert (words in button, named and named.group(1)) == (True, file)


def test_a_film_in_one_language_is_not_shown_in_the_other(settings):
    # Arrange
    settings.LANDING_FILMS = {"ja": "/media/videos/a.ja", "en": ""}
    # Act
    page = _landing("en")
    # Assert
    assert "data-story-film" not in page


def test_nothing_of_the_film_is_loaded_before_it_plays(settings):
    # Arrange
    settings.LANDING_FILMS = {"ja": "/media/videos/a.ja", "en": ""}
    # Act
    tag = re.search(r"<video[^>]*>", _story("ja")).group(0)
    # Assert
    assert ('preload="none"' in tag, "autoplay" in tag, "controls" in tag) == (
        True,
        False,
        True,
    )


def test_the_film_stands_between_the_first_line_and_why(settings):
    # Arrange
    settings.LANDING_FILMS = {"ja": "/media/videos/a.ja", "en": ""}
    story = _story("ja")
    # Act
    places = [story.find(m) for m in ("<h1", "<video", 'id="landing-story-why"')]
    # Assert
    assert -1 not in places and places == sorted(places)


@pytest.mark.parametrize("language", ["en", "ja"])
def test_the_failed_check_stands_beside_the_one_that_holds(language):
    # Arrange
    expected = {
        f"{screen}-{size}-{theme}-{language}"
        for screen in ("example", "changed")
        for size in ("wide", "phone")
        for theme in ("dark", "light")
    }
    # Act
    names = set(re.findall(r"landing-story/([\w-]+?)(?:\.\w+)?\.webp", _story(language)))
    # Assert
    assert names == expected


@pytest.mark.parametrize("language", ["en", "ja"])
def test_every_screen_is_shipped(language):
    # Arrange
    folder = Path(__file__).resolve().parents[3] / "apps/infra/public_app/static"
    pictures = folder / "public_app/images/landing-story"
    # Act
    missing = [
        f"changed-{size}-{theme}-{language}.webp"
        for size in ("wide", "phone")
        for theme in ("dark", "light")
        if not (pictures / f"changed-{size}-{theme}-{language}.webp").is_file()
    ]
    # Assert
    assert missing == []


def test_the_other_order_has_no_place_for_the_failed_check(settings):
    # Arrange
    settings.LANDING_STORY = "labyrinth"
    # Act
    story = _story()
    # Assert
    assert ("landing-story/example-" in story, "landing-story/changed-" in story) == (True, False)


# EOF
