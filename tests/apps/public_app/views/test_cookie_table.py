"""The cookie table lists the cookies the site sets, with how long they stay."""

import re

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
from django.utils import translation

from apps.infra.public_app.middlewares import LINK_COOKIE
from apps.infra.public_app.views.legal import cookie_policy


@pytest.fixture
def table(db, compiled_catalogs):
    request = RequestFactory().get("/cookies/")
    request.user = AnonymousUser()
    with translation.override("ja"):
        html = cookie_policy(request).content.decode()
    return html.split('<table class="cookie-table">', 1)[1].split("</table>", 1)[0]


def test_every_cookie_of_the_site_is_listed(table):
    # Arrange
    expected = [
        settings.SESSION_COOKIE_NAME,
        settings.CSRF_COOKIE_NAME,
        settings.LANGUAGE_COOKIE_NAME,
        LINK_COOKIE,
    ]
    # Act
    listed = re.findall(r"<tr>\s*<td>([^<]+)</td>", table)
    # Assert
    assert listed == expected


def test_the_stated_14_days_are_those_of_the_setting(table):
    # Arrange
    days = settings.REMEMBER_ME_SESSION_AGE // (24 * 60 * 60)
    # Act
    said = f"{days}日間" in table
    # Assert
    assert said


def test_the_japanese_table_has_no_english_words(table):
    # Arrange
    cells = re.findall(r"<td>([^<]+)</td>", table)
    # Act
    english = [cell for cell in cells if cell in ("Essential", "Session")]
    # Assert
    assert english == []


# EOF
