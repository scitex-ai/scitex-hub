"""Landing -> signup funnel: one obvious action, a reachable account entry, no internals.

Beta review 2026-12-15 (prod analytics, 14 days): 202 human landing sessions,
7 reached /auth/signup/. The landing offered two competing hero buttons, the
desktop header had no Sign in / Sign up, and the hero carousel showed an
internal agent roster. These tests pin the fixes as rendered HTML.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import reverse

ROOT = Path(settings.BASE_DIR)
AUTH_CSS = ROOT / "apps/infra/auth_app/static/auth_app/css/auth.css"
CAPTURES = (
    ROOT
    / "apps/infra/public_app/static/public_app/images/landing-v2/product-captures-eleven-apps-20261103.json"
)

#: Internal names that must never reach the public landing page: the agent
#: roster capture, fleet agent ids and infrastructure host names.
INTERNAL_MARKERS = (
    "agent-container-20261102",
    "scitex-apps-lead",
    "compute-03",
    "scitex-laptop",
    "NAS-0",
    "spartan",
)


class _Anchors(HTMLParser):
    """Collect <a> elements with their attributes and text."""

    def __init__(self):
        super().__init__()
        self.anchors: list[dict] = []
        self._open: dict | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._open = {"attrs": dict(attrs), "text": ""}
            self.anchors.append(self._open)

    def handle_data(self, data):
        if self._open is not None:
            self._open["text"] += data

    def handle_endtag(self, tag):
        if tag == "a":
            self._open = None


def _anchors(html: str) -> list[dict]:
    parser = _Anchors()
    parser.feed(html)
    return parser.anchors


def _between(html: str, start: str, end: str) -> str:
    if start not in html:
        return ""
    return html.split(start, 1)[1].split(end, 1)[0]


def _header_row(html: str) -> str:
    return _between(html, 'class="global-header-inner"', 'id="mobile-header-menu"')


@pytest.fixture(name="landing_html")
def _landing_html(client):
    return client.get(reverse("public_app:landing")).content.decode("utf-8", "replace")


@pytest.fixture(name="hero_html")
def _hero_html(landing_html):
    return _between(landing_html, 'class="landing-v2-hero"', "</section>")


@pytest.fixture(name="start_free")
def _start_free(hero_html):
    found = [a for a in _anchors(hero_html) if a["attrs"].get("id") == "cta-start-free"]
    return found[0] if len(found) == 1 else {"attrs": {}, "text": ""}


@pytest.fixture(name="log_in")
def _log_in(hero_html):
    found = [a for a in _anchors(hero_html) if a["attrs"].get("id") == "cta-log-in"]
    return found[0] if len(found) == 1 else {"attrs": {}, "text": ""}


@pytest.fixture(name="hero_copy")
def _hero_copy(hero_html):
    """The text column of the hero, without the screenshot gallery."""
    return _between(hero_html, 'class="landing-v2-hero-copy"', 'class="landing-v2-hero-gallery"')


@pytest.fixture(name="member_signup_html")
def _member_signup_html(client, django_user_model):
    user = django_user_model.objects.create_user(
        username="header-auth-probe", password="x"
    )
    client.force_login(user)
    return client.get(reverse("auth_app:signup")).content.decode("utf-8", "replace")


# --- 1. two hero buttons: start free, log in ---------------------------------------


@pytest.mark.django_db
def test_landing_renders_the_hero_for_anonymous_visitors(landing_html):
    # Arrange
    marker = 'id="landing-v2-title"'
    # Act
    present = marker in landing_html
    # Assert
    assert present


@pytest.mark.django_db
def test_start_free_cta_links_to_signup_by_url_name(start_free):
    # Arrange
    expected = reverse("auth_app:signup")
    # Act
    href = start_free["attrs"].get("href")
    # Assert
    assert href == expected


@pytest.mark.django_db
def test_start_free_cta_says_start_free_no_card_required(start_free):
    # Arrange
    label = "Start free (no card required)"
    # Act
    text = start_free["text"].strip()
    # Assert
    assert text == label


@pytest.mark.django_db
def test_hero_actions_hold_exactly_two_buttons(hero_html):
    # Arrange: operator 2026-12-17 -- "Start free" and "Log in", nothing else.
    actions = _between(hero_html, 'class="landing-v2-actions"', "</div>")
    # Act
    ids = [a["attrs"].get("id") for a in _anchors(actions)]
    # Assert
    assert ids == ["cta-start-free", "cta-log-in"]


@pytest.mark.django_db
def test_log_in_cta_links_to_signin_by_url_name(log_in):
    # Arrange
    expected = reverse("auth_app:signin")
    # Act
    href = log_in["attrs"].get("href")
    # Assert
    assert href == expected


@pytest.mark.django_db
def test_log_in_cta_says_log_in(log_in):
    # Arrange
    label = "Log in"
    # Act
    text = log_in["text"].strip()
    # Assert
    assert text == label


@pytest.mark.django_db
def test_log_in_cta_is_a_button_not_a_text_link(log_in):
    # Arrange: a bare text link was hard to tap on a phone.
    expected = {"landing-v2-button", "landing-v2-button-quiet"}
    # Act
    classes = set(log_in["attrs"].get("class", "").split())
    # Assert
    assert expected <= classes


@pytest.mark.django_db
def test_hero_drops_the_competing_try_free_button(hero_html):
    # Arrange
    old_label = "Try SciTeX® Cloud free"
    # Act
    present = old_label in hero_html
    # Assert
    assert not present


@pytest.mark.django_db
@pytest.mark.parametrize(
    "removed",
    [
        'href="#pricing"',
        "See pricing",
        'href="/demo/"',
        "verify itself",
        "Already have an account?",
        'class="landing-v2-signin"',
        'class="landing-v2-cta-note"',
    ],
)
def test_hero_copy_holds_no_extra_links_or_notes(hero_copy, removed):
    # Arrange: pricing has a header tab; the demo is linked further down.
    marker = removed
    # Act
    present = marker in hero_copy
    # Assert
    assert not present


@pytest.mark.django_db
def test_hero_copy_holds_only_the_two_cta_links(hero_copy):
    # Arrange
    expected = [reverse("auth_app:signup"), reverse("auth_app:signin")]
    # Act
    hrefs = [
        a["attrs"].get("href")
        for a in _anchors(hero_copy)
        if a["attrs"].get("href", "").startswith("/")
        or a["attrs"].get("href", "").startswith("#pricing")
    ]
    # Assert
    assert hrefs == expected


@pytest.mark.django_db
def test_hero_buttons_render_in_japanese(client):
    # Arrange
    client.cookies["django_language"] = "ja"
    # Act
    html = client.get(reverse("public_app:landing"), HTTP_ACCEPT_LANGUAGE="ja")
    actions = _between(
        html.content.decode("utf-8", "replace"), 'class="landing-v2-actions"', "</div>"
    )
    labels = [a["text"].strip() for a in _anchors(actions)]
    # Assert
    assert labels == ["無料で始める（カード不要）", "ログイン"]


# --- 2. header Sign in / Sign up for anonymous visitors -----------------


@pytest.mark.django_db
def test_header_links_sign_in_for_anonymous_visitors(landing_html):
    # Arrange
    row = _header_row(landing_html)
    # Act
    links = {a["attrs"].get("href"): a["text"].strip() for a in _anchors(row)}
    # Assert
    assert links.get(reverse("auth_app:signin")) == "Sign in"


@pytest.mark.django_db
def test_header_links_sign_up_for_anonymous_visitors(landing_html):
    # Arrange
    row = _header_row(landing_html)
    # Act
    links = {a["attrs"].get("href"): a["text"].strip() for a in _anchors(row)}
    # Assert
    assert links.get(reverse("auth_app:signup")) == "Sign up"


@pytest.mark.django_db
def test_header_renders_for_signed_in_users(member_signup_html):
    # Arrange
    marker = 'class="global-header-inner"'
    # Act
    present = marker in member_signup_html
    # Assert
    assert present


@pytest.mark.django_db
def test_header_hides_sign_in_and_sign_up_from_signed_in_users(member_signup_html):
    # Arrange
    row = _header_row(member_signup_html)
    # Act
    present = 'id="header-auth-actions"' in row
    # Assert
    assert not present


# --- 3. no internal names on the landing --------------------------------


@pytest.mark.django_db
def test_landing_html_has_no_internal_names(landing_html):
    # Arrange
    html = landing_html.lower()
    # Act
    leaked = [m for m in INTERNAL_MARKERS if m.lower() in html]
    # Assert
    assert leaked == []


def test_capture_manifest_no_longer_publishes_the_agent_roster():
    # Arrange
    captures = json.loads(CAPTURES.read_text())["captures"]
    # Act
    apps = {c["app"] for c in captures}
    # Assert
    assert "agent-container" not in apps


# --- 4. signup form width cap -------------------------------------------


def test_auth_container_caps_the_form_width_between_440_and_480px():
    # Arrange: .container's max-width is `var(--container-max-width) !important`,
    # so the cap must set the variable, not max-width itself (which loses).
    css = re.sub(r"/\*.*?\*/", "", AUTH_CSS.read_text(), flags=re.DOTALL)
    rule = re.search(r"\.auth-container\s*\{([^}]*)\}", css)
    # Act
    cap = re.search(
        r"--container-max-width\s*:\s*(\d+)px", rule.group(1) if rule else ""
    )
    # Assert
    assert cap is not None and 440 <= int(cap.group(1)) <= 480


@pytest.mark.django_db
def test_signup_page_wraps_the_form_in_the_capped_container(client):
    # Arrange
    url = reverse("auth_app:signup")
    # Act
    html = client.get(url).content.decode("utf-8", "replace")
    # Assert
    assert 'class="container auth-container"' in html
