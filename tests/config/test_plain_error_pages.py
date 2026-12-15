"""Visitors never see Django's technical error pages (config/plain_error_pages.py).

Real requests through the real middleware stack with DEBUG on, as on the dev
server. This module is its own URLconf: one view that fails, one that raises
Http404, one that answers normally.
"""

from __future__ import annotations

import os

import pytest
from django.http import Http404, HttpResponse
from django.test import Client
from django.urls import path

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
]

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


def test_an_unmatched_path_answers_404(debug_on):
    # Arrange
    url = "/no-such-page/"
    # Act
    response = _get(url)
    # Assert
    assert response.status_code == 404


def test_an_unmatched_path_does_not_list_the_url_patterns(debug_on):
    # Arrange
    url = "/no-such-page/"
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
