"""Visitors never see Django's technical error pages (config/plain_error_pages.py).

Real requests through the real middleware stack with DEBUG on, as on the dev
server. This module is its own URLconf: one view that fails, one that raises
Http404, one that answers normally, then everything the dev server serves.
The hub's 404 page extends the site layout, which reverses hub URL names, and
the dev browser-reload middleware reverses ``django_browser_reload:events``
on every HTML answer; without the dev server's URLs both raise NoReverseMatch.
"""

from __future__ import annotations

import copy
import os

import pytest
from django.http import Http404, HttpResponse
from django.test import Client
from django.urls import Resolver404, include, path, resolve

import config.urls
from config.plain_error_pages import TECHNICAL_PAGES_ENV

SECRET_DETAIL = "content() got an unexpected keyword argument 'latex_program'"


def _fails(request):
    raise TypeError(SECRET_DETAIL)


def _missing(request):
    raise Http404("no such survey run")


def _fine(request):
    return HttpResponse("fine")


urlpatterns = [
    path("fails/", _fails),
    path("missing/", _missing),
    path("fine/", _fine),
    # config/urls.py adds this only when DEBUG is on at import, which the
    # dev server has and pytest (DEBUG forced off) does not.
    path("__reload__/", include("django_browser_reload.urls")),
    *config.urls.urlpatterns,
]

# The <str:username>/ catch-all resolves nearly every path (then answers 404
# from its view); the dot fails its <slug:slug> segment, so this one matches
# no pattern and exercises the handler-built 404.
UNMATCHED_PATH = "/no/such.page/"

pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]


def _set_env(name, value):
    previous = os.environ.pop(name, None)
    if value is not None:
        os.environ[name] = value
    return previous


def _restore_env(name, previous):
    os.environ.pop(name, None)
    if previous is not None:
        os.environ[name] = previous


@pytest.fixture
def debug_on(settings):
    settings.DEBUG = True
    previous = _set_env(TECHNICAL_PAGES_ENV, None)
    yield
    _restore_env(TECHNICAL_PAGES_ENV, previous)


@pytest.fixture
def technical_pages_requested(settings):
    settings.DEBUG = True
    previous = _set_env(TECHNICAL_PAGES_ENV, "1")
    yield
    _restore_env(TECHNICAL_PAGES_ENV, previous)


@pytest.fixture
def broken_hub_pages(settings, tmp_path, debug_on):
    """The hub's 404.html and 500.html raise while rendering."""
    for name in ("404.html", "500.html"):
        (tmp_path / name).write_text("{% url 'no_such_route_anywhere' %}")
    templates = copy.deepcopy(settings.TEMPLATES)
    templates[0]["DIRS"] = [tmp_path, *templates[0]["DIRS"]]
    settings.TEMPLATES = templates


def _get(url, accept="text/html"):
    return Client(raise_request_exception=False).get(url, HTTP_ACCEPT=accept)


def test_an_uncaught_exception_answers_500(debug_on):
    # Arrange
    url = "/fails/"
    # Act
    response = _get(url)
    # Assert
    assert response.status_code == 500


def test_an_uncaught_exception_hides_the_traceback(debug_on):
    # Arrange
    url = "/fails/"
    # Act
    response = _get(url)
    # Assert
    assert "latex_program" not in response.content.decode()


def test_a_non_html_client_gets_one_line_not_the_traceback(debug_on):
    # Arrange
    url = "/fails/"
    # Act
    response = _get(url, accept="application/json")
    # Assert
    assert response.content == b"Server Error (500)\n"


def test_the_unmatched_path_matches_no_url_pattern():
    # Arrange
    url = UNMATCHED_PATH
    # Act / Assert
    with pytest.raises(Resolver404):
        resolve(url)


def test_an_unmatched_path_answers_404(debug_on):
    # Arrange
    url = UNMATCHED_PATH
    # Act
    response = _get(url)
    # Assert
    assert response.status_code == 404


def test_an_unmatched_path_does_not_list_the_url_patterns(debug_on):
    # Arrange
    url = UNMATCHED_PATH
    # Act
    response = _get(url)
    # Assert
    assert "URLconf" not in response.content.decode()


def test_a_view_raising_http404_does_not_show_the_debug_page(debug_on):
    # Arrange
    url = "/missing/"
    # Act
    response = _get(url)
    # Assert
    assert "Raised by" not in response.content.decode()


def test_a_normal_answer_is_left_alone(debug_on):
    # Arrange
    url = "/fine/"
    # Act
    response = _get(url)
    # Assert
    assert response.content == b"fine"


def test_a_developer_can_opt_back_into_the_technical_page(technical_pages_requested):
    # Arrange
    url = "/fails/"
    # Act
    response = _get(url)
    # Assert
    assert "latex_program" in response.content.decode()


def test_a_broken_500_page_still_answers_500(broken_hub_pages):
    # Arrange
    url = "/fails/"
    # Act
    response = _get(url)
    # Assert
    assert response.status_code == 500


def test_a_broken_500_page_falls_back_to_the_static_page(broken_hub_pages):
    # Arrange
    url = "/fails/"
    # Act
    response = _get(url)
    # Assert
    assert "<h1>Server Error</h1>" in response.content.decode()


def test_a_broken_404_page_still_answers_404(broken_hub_pages):
    # Arrange
    url = UNMATCHED_PATH
    # Act
    response = _get(url)
    # Assert
    assert response.status_code == 404


def test_a_broken_404_page_falls_back_to_the_static_page(broken_hub_pages):
    # Arrange
    url = "/missing/"
    # Act
    response = _get(url)
    # Assert
    assert "<h1>Page Not Found</h1>" in response.content.decode()
