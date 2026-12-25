"""Names are shown as text, and links people give about themselves lead to web pages."""

from __future__ import annotations

import pytest

from apps.infra.accounts_app.models import UserProfile
from apps.infra.organizations_app.models import Organization
from apps.infra.public_app.templatetags.module_icons import build_module_icon_html
from apps.user_content import is_web_address
from apps.workspace.writer_app.services.version_control.diff_utils import DiffUtils

pytestmark = pytest.mark.security

TAGGED = "<img src=x onerror=f()>"
OTHER_KINDS = [
    "javascript:f()",
    " JavaScript:f()",
    "java\tscript:f()",
    "data:text/html,x",
    "vbscript:f()",
    "",
    None,
]


@pytest.mark.parametrize("value", OTHER_KINDS)
def test_other_kinds_of_address_are_not_linked(value):
    # Arrange
    address = value
    # Act
    linked = is_web_address(address)
    # Assert
    assert linked is False


@pytest.mark.parametrize(
    "value", ["https://example.org/a?b#c", "http://example.org", "example.org", "/a/"]
)
def test_web_and_relative_addresses_are_linked(value):
    # Arrange
    address = value
    # Act
    linked = is_web_address(address)
    # Assert
    assert linked is True


def test_a_profile_links_only_web_addresses():
    # Arrange
    profile = UserProfile(
        website="javascript:f()",
        google_scholar="https://scholar.example.org/x",
        twitter="lab",
    )
    # Act
    links = profile.get_social_links()
    # Assert
    assert links == [
        ("Google Scholar", "https://scholar.example.org/x"),
        ("Twitter", "https://twitter.com/lab"),
    ]


@pytest.mark.parametrize(
    ("website", "link"),
    [("javascript:f()", ""), ("https://example.org", "https://example.org"), ("", "")],
)
def test_an_organization_links_only_a_web_address(website, link):
    # Arrange
    organization = Organization(name="Lab", website=website)
    # Act
    shown = organization.website_link
    # Assert
    assert shown == link


def test_an_apps_icon_is_a_class_name():
    # Arrange
    icon = 'fas fa-pen" onmouseover="f()'
    # Act
    html = build_module_icon_html("dev__a__b", icon_fa=icon)
    # Assert
    assert html == '<i class="fas fa-pen&quot; onmouseover=&quot;f()"></i>'


@pytest.mark.parametrize(
    "diff",
    [
        {
            "type": "unified",
            "changes": [
                {"header": TAGGED, "lines": [{"type": "add", "content": TAGGED}]}
            ],
        },
        {
            "type": "word_level",
            "changes": [
                {"type": "equal", "words": [TAGGED]},
                {"type": "insert", "words": [TAGGED]},
                {"type": "delete", "words": [TAGGED]},
                {"type": "replace", "old_words": [TAGGED], "new_words": [TAGGED]},
            ],
        },
    ],
    ids=["unified", "word_level"],
)
def test_a_comparison_shows_the_manuscript_as_text(diff):
    # Arrange
    utils = DiffUtils()
    # Act
    html = utils.generate_diff_html(diff)
    # Assert
    assert ("<img" in html, "&lt;img src=x" in html) == (False, True)
