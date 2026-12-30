"""The first page as one story (``LANDING_STORY``), in both of its orders.

What it shows is compared here with the example paper's own files, read a second
way. What the page had before, prices and legal texts included, must not change.
"""

from __future__ import annotations

import csv
import html
import json
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from apps.infra.project_app.models import Project
from apps.infra.public_app.services.landing_story import EXAMPLE, read_story

pytestmark = pytest.mark.django_db
REPO = Path(__file__).resolve().parents[3]
STATIC = REPO / "apps/infra/public_app/static/public_app"
STYLES = STATIC / "css/landing/landing-story.css"
DRAWING = REPO / "scripts/landing/story_art.py"
READER = "/apps/live-paper/?project=story-owner/example#claim-seedling_difference"
CARDS = ("data", "calc", "plot", "paper")


@pytest.fixture(name="example")
def _example(tmp_path):
    root = tmp_path / "example"
    shutil.copytree(EXAMPLE, root)
    return root


@pytest.fixture(name="shown")
def _shown(example, settings):
    """The deployment shows *example* publicly."""
    cache.clear()
    owner = User.objects.create_user("story-owner")
    Project.objects.bulk_create(
        [
            Project(
                name="example",
                slug="example",
                owner=owner,
                visibility="public",
                local_path=str(example),
            )
        ]
    )
    settings.SCITEX_HUB_SHOWCASE_PROJECT = "story-owner/example"
    return example


@pytest.fixture(name="order", autouse=True, params=["why-first", "labyrinth"])
def _order(request, settings):
    settings.LANDING_STORY = request.param
    return request.param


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


def _part(page: str, start: str, stop: str) -> str:
    """A part of the page without what is new in every answer."""
    part = page.split(start, 1)[1].split(stop, 1)[0]
    return re.sub(r'(csrfmiddlewaretoken" value=|nonce=)"[^"]*"', "", part)


def _heights() -> dict[str, list[str]]:
    groups = {"A": [], "B": []}
    with (EXAMPLE / "data/seedlings.csv").open() as stream:
        for row in csv.DictReader(stream):
            groups[row["lamp"]].append(row["height_mm"])
    return groups


def _mean(texts: list[str]) -> float:
    return statistics.fmean(map(float, texts))


# --- the switch ------------------------------------------------------------------


def test_it_is_off_until_a_deployment_switches_it_on():
    # Arrange
    source = (REPO / "config/settings/settings_shared.py").read_text()
    # Act
    default = re.search(r'"SCITEX_HUB_LANDING_STORY", "(.*?)"\)', source)
    # Assert
    assert default.group(1) == ""


def test_switched_off_the_page_stands_as_before(settings):
    # Arrange
    settings.LANDING_STORY = ""
    # Act
    page = _landing()
    # Assert
    assert ("landing-story" in page, 'id="landing-v2-title"' in page) == (False, True)


@pytest.mark.parametrize("language", ["en", "ja"])
@pytest.mark.parametrize(
    "start, stop",
    [('landing-v2-role-list">', "</ul>"), ('id="provenance"', "</section>")],
)
@pytest.mark.parametrize("order", ["labyrinth"], indirect=True)
def test_after_the_labyrinth_the_points_and_the_provenance_stay(
    settings, start, stop, language
):
    # Arrange
    with_story = _part(_landing(language), start, stop)
    settings.LANDING_STORY = ""
    # Act
    before = _part(_landing(language), start, stop)
    # Assert
    assert with_story == before


@pytest.mark.parametrize("language", ["en", "ja"])
@pytest.mark.parametrize(
    "start, stop",
    [
        ('class="landing-v2-stage', "</p>"),
        ('id="demo"', "</section>"),
        ('id="open-source"', "</section>"),
        ('id="pricing"', "</section>"),
        ("<footer", "</footer>"),
    ],
)
def test_the_rest_of_the_page_does_not_change(settings, start, stop, language):
    # Arrange
    with_story = _part(_landing(language), start, stop)
    settings.LANDING_STORY = ""
    # Act
    before = _part(_landing(language), start, stop)
    # Assert
    assert with_story == before


@pytest.mark.parametrize(
    "mark",
    ["<h1", 'id="cta-start-free"', 'id="cta-log-in"', 'id="overview"', 'id="home"']
    + ['class="landing-v2-stage', "data-landing-carousel "],
)
def test_nothing_stands_twice_on_the_page(mark):
    # Arrange
    page = _landing()
    # Act
    count = page.count(mark)
    # Assert
    assert count == 1


# --- what it says is what the files say --------------------------------------------


def test_the_heights_are_the_first_of_each_group_and_their_number():
    # Arrange
    rows = re.findall(r'<p class="story__group">(.*?)</p>', _story(), re.S)
    # Act
    shown = [
        (re.findall(r"<span>([\d.]+)</span>", row), _text(row).split()[-2:])
        for row in rows
    ]
    # Assert
    assert shown == [
        (heights[:4], [str(len(heights)), "plants"])
        for heights in _heights().values()
    ]


def test_the_number_is_the_difference_of_the_means_everywhere():
    # Arrange
    groups = _heights()
    difference = f"{_mean(groups['B']) - _mean(groups['A']):.1f}"
    story = _story()
    # Act
    ring = re.search(r"</small>([\d.]+)<small", story).group(1)
    sentences = re.findall(r"Plant B is <b>([\d.]+) mm</b> taller", story)
    # Assert
    assert {ring, *sentences} == {difference}


def test_the_calculation_on_the_page_works_out():
    # Arrange
    line = _story().split('class="story__sum">', 1)[1].split("</p>")[0]
    # Act
    b, a = re.search(r"<span>([\d.]+) − ([\d.]+)</span>", line).groups()
    # Assert
    assert f"{float(b) - float(a):.1f}" == read_story(EXAMPLE)["number"]


def test_the_figure_has_a_dot_for_every_seedling():
    # Arrange
    dots = _story().split('class="story__dots', 1)[1].split("</svg>")[0]
    # Act
    count = dots.count("<circle")
    # Assert
    assert count == sum(map(len, _heights().values()))


def test_the_plants_are_drawn_to_scale():
    # Arrange
    groups, plants = _heights(), read_story(EXAMPLE)["plants"]
    # Act
    drawn = [plants["ground"] - plants[name] for name in ("a", "b")]
    # Assert
    assert drawn == pytest.approx([_mean(groups["A"]), _mean(groups["B"])], abs=0.06)


def test_the_words_before_the_number_stand_in_the_abstract():
    # Arrange
    folder = EXAMPLE / ".scitex/writer/01_manuscript/contents"
    abstract = (folder / "abstract.tex").read_text()
    # Act
    quote = read_story(EXAMPLE)
    # Assert
    assert (
        rf"{quote['before']} \vclaim{{seedling_difference}}"
        f"~{quote['unit']} {quote['after']} (" in abstract
    )


@pytest.mark.parametrize(
    "name, old, new",
    [
        # one height that moves the difference, and one that does not
        ("scripts/make_seedlings_out/data/seedlings.csv", "40,B,53.2", "40,B,73.2"),
        ("scripts/make_seedlings_out/data/seedlings.csv", "40,B,53.2", "40,B,53.3"),
        ("scripts/compare_seedlings.py", "np.mean(height_b)", "np.median(height_b)"),
        ("claims.json", '"claim_value": "6.9"', '"claim_value": "6.8"'),
    ],
)
def test_there_is_no_story_when_the_example_no_longer_matches(example, name, old, new):
    # Arrange
    text = (example / name).read_text()
    (example / name).write_text(text.replace(old, new))
    # Act
    story = read_story(example)
    # Assert
    assert (old in text, story) == (True, None)


@pytest.mark.parametrize("order", ["labyrinth"], indirect=True)
@pytest.mark.parametrize(
    "language, words",
    [
        ("en", "Whether the conclusion is right is for people to judge."),
        ("ja", "結論が正しいかどうかは、人が考えます。"),
        ("en", "taller (example paper, made-up data)"),
        ("ja", "（見本の論文。データは作りもの）"),
        ("ja", "RECORD FORWARD"),
        ("ja", "VERIFY BACKWARD"),
    ],
)
def test_it_says_what_it_does_not_show_and_that_the_data_are_made_up(language, words):
    # Arrange
    story = _story(language)
    # Act
    text = _text(story)
    # Assert
    assert words in text


@pytest.mark.parametrize("word", ["prove", "guarantee", "証明", "保証", "必ず"])
@pytest.mark.parametrize("language", ["en", "ja"])
def test_it_promises_no_right_results(word, language):
    # Arrange
    story = _story(language)
    # Act
    text = _text(story).lower()
    # Assert
    assert word not in text


# --- where it leads ----------------------------------------------------------------


@pytest.mark.parametrize("order", ["labyrinth"], indirect=True)
def test_every_link_of_the_story_has_its_address(shown):
    # Arrange
    expected = [
        "/auth/signup/",
        "/auth/signin/",
        READER,
        READER,
        "/auth/signup/",
        "/auth/signin/",
        READER,
        "https://github.com/scitex-ai/scitex-clew",
        "/privacy/",
        "/tokushoho-en/",
    ]
    # Act
    addresses = re.findall(r'<a [^>]*href="([^"]+)"', _story())
    # Assert
    assert addresses == expected


@pytest.mark.parametrize("why", ["no public example", "another number"])
def test_nothing_invites_to_an_example_that_is_not_there(shown, settings, why):
    # Arrange
    if why == "another number":
        claims = (shown / "claims.json").read_text()
        (shown / "claims.json").write_text(claims.replace('"6.9"', '"6.8"'))
    else:
        settings.SCITEX_HUB_SHOWCASE_PROJECT = "nobody/nothing"
    # Act
    story = _story()
    # Assert
    assert ("story__group" in story, "live-paper" in story) == (True, False)


@pytest.mark.parametrize("language", ["en", "ja"])
def test_the_real_screen_comes_in_the_language_of_the_page(language):
    # Arrange
    expected = {
        f"example-{size}-{theme}-{language}"
        for size in ("wide", "phone")
        for theme in ("dark", "light")
    }
    # Act
    names = set(
        re.findall(
            r"landing-story/(example-[\w-]+?)(?:\.\w+)?\.webp", _story(language)
        )
    )
    # Assert
    assert names == expected


# --- how it is made ----------------------------------------------------------------


def test_the_drawing_is_the_one_that_the_script_draws():
    # Arrange
    command = [sys.executable, str(DRAWING), "--check"]
    # Act
    answer = subprocess.run(command, capture_output=True, text=True, timeout=120)
    # Assert
    assert answer.returncode == 0, answer.stderr or f"run: python {DRAWING}"


@pytest.mark.parametrize("card", CARDS)
@pytest.mark.parametrize("layout", ["WIDE", "PHONE"])
def test_the_thread_meets_the_cards_where_the_styles_put_them(layout, card):
    # Arrange
    code = (
        "import json, story_layouts as s;"
        f"b = s.{layout}.{card}; print(json.dumps([b.x, b.y, b.w, b.h]))"
    )
    drawn = subprocess.run(
        [sys.executable, "-c", code],
        cwd=DRAWING.parent, capture_output=True, text=True, check=True,
    )  # fmt: skip
    wide, phone = STYLES.read_text().split("@media (max-width: 1023px)")
    # Act
    rule = re.search(
        rf"\.story__card--{card} \{{ --x: (\d+); --y: (\d+); --w: (\d+); --h: (\d+);",
        wide if layout == "WIDE" else phone,
    )
    # Assert
    assert [int(value) for value in rule.groups()] == json.loads(drawn.stdout)


def test_the_movement_asks_no_box_of_a_mask():
    """Firefox answers 0 for it: the movement broke and parts stayed hidden."""
    # Arrange
    script = (STATIC / "js/landing-story.js").read_text()
    # Act
    asked = "getBBox(" in script
    # Assert
    assert not asked


def test_the_menu_in_one_row_comes_with_the_story_only():
    # Arrange
    menu = (STATIC / "css/landing/section-nav.css").read_text()
    # Act
    sideways = ["overflow-x: auto" in text for text in (menu, STYLES.read_text())]
    # Assert
    assert sideways == [False, True]


@pytest.mark.parametrize("name", ["landing-story.css", "landing-story-why.css"])
def test_the_size_of_the_story_does_not_hang_on_a_container(name):
    """With cqw the browser kept a width of 1 px for a second: the page collapsed."""
    # Arrange
    styles = (STYLES.parent / name).read_text()
    # Act
    units = re.findall(r"\d(?:cqw|cqi|cqh)\b|container-type", styles)
    # Assert
    assert units == []


def test_the_page_is_complete_without_script_and_without_motion():
    # Arrange
    condition = "@media screen and (prefers-reduced-motion: no-preference)"
    # Act
    standing, moving = STYLES.read_text().split(condition)
    # Assert
    assert ("animation" in standing, "animation" in moving) == (False, True)


# EOF
