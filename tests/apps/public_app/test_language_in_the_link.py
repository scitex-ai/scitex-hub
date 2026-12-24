"""A link carries the language of the page (``?lang=ja``), for this visit only."""

from __future__ import annotations

import re

import pytest
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.utils.cache import patch_cache_control

from apps.infra.public_app.middlewares import (
    LINK_COOKIE,
    EnglishDefaultLanguageMiddleware,
)

pytestmark = pytest.mark.django_db

PAGE = "/landing/"


def _language(response) -> str:
    return re.search(r'<html[^>]*\blang="(\w+)"', response.content.decode()).group(1)


@pytest.fixture(name="visitor")
def _visitor():
    """A browser set to Japanese, which says nothing here: English is the default."""
    return Client(headers={"Accept-Language": "ja"})


def test_the_browser_alone_changes_nothing(visitor):
    # Arrange
    # Act
    page = visitor.get(PAGE)
    # Assert
    assert (_language(page), LINK_COOKIE in page.cookies) == ("en", False)


def test_a_link_sets_the_language_of_its_page_and_of_the_next(visitor):
    # Arrange
    first = visitor.get(PAGE + "?lang=ja")
    # Act
    second = visitor.get("/contact/")
    # Assert
    assert (_language(first), _language(second)) == ("ja", "ja")


def test_the_visit_ends_with_the_browser(visitor):
    # Arrange
    # Act
    cookie = visitor.get(PAGE + "?lang=ja").cookies[LINK_COOKIE]
    # Assert: no age and no date of its own.
    assert (cookie["max-age"], cookie["expires"], bool(cookie["httponly"])) == ("", "", True)


def test_a_later_link_goes_before_an_earlier_one(visitor):
    # Arrange
    visitor.get(PAGE + "?lang=ja")
    # Act
    page = visitor.get(PAGE + "?lang=en")
    # Assert
    assert (_language(page), _language(visitor.get(PAGE))) == ("en", "en")


@pytest.mark.parametrize("given", ["fr", "", "ja-JP", "<b>", "ja%0d%0aX:1"])
def test_an_unknown_language_does_nothing(visitor, given):
    # Arrange
    # Act
    page = visitor.get(f"{PAGE}?lang={given}")
    # Assert
    assert (_language(page), LINK_COOKIE in page.cookies) == ("en", False)


@pytest.mark.parametrize(("chosen", "linked"), [("en", "ja"), ("ja", "en")])
def test_the_choice_in_the_footer_wins_before_and_after(visitor, chosen, linked):
    # Arrange: chosen on a page that a link had opened in the other language.
    address = f"{PAGE}?lang={linked}"
    visitor.get(address)
    visitor.post("/i18n/setlang/", {"language": chosen, "next": address})
    # Act
    seen = [_language(visitor.get(where)) for where in (address, PAGE)]
    # Assert
    assert seen == [chosen, chosen]


def test_the_other_parameters_of_the_address_are_kept():
    # Arrange
    seen = {}

    def view(request):
        seen.update(request.GET.dict(), path=request.get_full_path())
        return HttpResponse("<html>")

    address = "/demo/?utm_source=film&lang=ja&step=2"
    # Act: the page is answered where it is, no detour that could lose them.
    status = EnglishDefaultLanguageMiddleware(view)(RequestFactory().get(address)).status_code
    # Assert
    assert (status, seen) == (
        200, {"utm_source": "film", "lang": "ja", "step": "2", "path": address})


@pytest.mark.parametrize("address", ["", "?lang=ja"])
def test_every_page_tells_caches_that_it_hangs_on_cookies(visitor, address):
    # Arrange
    # Act
    vary = visitor.get(PAGE + address)["Vary"]
    # Assert
    assert "cookie" in vary.lower()


def test_a_page_opened_by_a_link_is_kept_by_no_cache_for_others():
    # Arrange: a page that would be public otherwise.
    def view(_request):
        response = HttpResponse("<html>")
        patch_cache_control(response, public=True, max_age=600)
        return response

    answer = EnglishDefaultLanguageMiddleware(view)
    # Act
    plain, linked = (answer(RequestFactory().get(PAGE + q))["Cache-Control"] for q in ("", "?lang=ja"))
    # Assert
    assert ("public" in plain, "public" in linked, "private" in linked) == (True, False, True)


@pytest.mark.parametrize("request_of", [
    lambda make: make.get("/api/v1/me?lang=ja"),
    lambda make: make.get("/terms/?lang=ja"),
    lambda make: make.get("/tokushoho-en/?lang=ja"),
    lambda make: make.post("/landing/?lang=ja"),
    lambda make: make.get("/apps/x/api/voices?lang=ja", headers={"Sec-Fetch-Dest": "empty"}),
])
def test_what_is_no_page_view_or_has_its_own_lang_is_left_alone(request_of):
    # Arrange
    request = request_of(RequestFactory())
    # Act
    response = EnglishDefaultLanguageMiddleware(lambda _r: HttpResponse("<html>"))(request)
    # Assert
    assert (LINK_COOKIE in response.cookies, request.META.get("HTTP_ACCEPT_LANGUAGE", "")) == (False, "")


# EOF
