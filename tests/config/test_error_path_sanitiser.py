"""Error answers never carry absolute server paths (config/error_path_sanitiser.py).

The text-level tests pin what is replaced and what is left alone. The request
tests send real requests through the real middleware stack: this module is its
own URLconf, with plain Django views, a DRF view and a streaming view whose
error messages name server paths the way a failed file read does.
"""

from __future__ import annotations

import logging
import os

import pytest
from django.http import (
    HttpResponseServerError,
    JsonResponse,
    StreamingHttpResponse,
)
from django.test import Client
from django.urls import include, path
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

import config.urls
from config.error_path_sanitiser import sanitise_text
from config.plain_error_pages import TECHNICAL_PAGES_ENV

USER_FILE = "/app/data/users/alice/proj/first-study/figures/plot_data/plot_000_x.csv"
LIBRARY_FILE = "/usr/lib/python3.12/site-packages/figrecipe/_io/load.py"
HOST_FILE = "/home/ywatanabe/proj/scitex-hub/src/scitex_hub/views.py"


def _json_500(request):
    return JsonResponse(
        {"error": f"recipe data file not found: {USER_FILE}"}, status=500
    )


def _json_400(request):
    return JsonResponse({"error": f"cannot read {LIBRARY_FILE}"}, status=400)


def _json_200(request):
    return JsonResponse({"path": USER_FILE})


def _html_500(request):
    return HttpResponseServerError(f"<p>failed at {HOST_FILE}</p>")


def _streamed_500(request):
    return StreamingHttpResponse(iter([USER_FILE]), status=500)


class _DrfMissing(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        raise NotFound(f"No such file: {USER_FILE}")


urlpatterns = [
    path("json-500/", _json_500),
    path("json-400/", _json_400),
    path("json-200/", _json_200),
    path("html-500/", _html_500),
    path("streamed-500/", _streamed_500),
    path("drf-missing/", _DrfMissing.as_view()),
    path("__reload__/", include("django_browser_reload.urls")),
    *config.urls.urlpatterns,
]

pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]


def _get(url, accept="application/json"):
    return Client(raise_request_exception=False).get(url, HTTP_ACCEPT=accept)


# --- text level -------------------------------------------------------------


def test_a_user_project_path_becomes_project_relative():
    # Arrange
    text = f"recipe data file not found: {USER_FILE}"
    # Act
    result = sanitise_text(text)
    # Assert
    assert result == "recipe data file not found: figures/plot_data/plot_000_x.csv"


def test_a_library_path_keeps_only_the_file_name():
    # Arrange
    text = f'File "{LIBRARY_FILE}", line 3'
    # Act
    result = sanitise_text(text)
    # Assert
    assert result == 'File ".../load.py", line 3'


def test_a_host_home_path_is_removed():
    # Arrange
    text = f"failed at {HOST_FILE}"
    # Act
    result = sanitise_text(text)
    # Assert
    assert "/home/" not in result


def test_a_web_address_is_left_alone():
    # Arrange
    text = "see https://scitex.ai/home/docs/start/ for help"
    # Act
    result = sanitise_text(text)
    # Assert
    assert result == text


def test_a_link_in_an_html_attribute_is_left_alone():
    # Arrange
    text = '<a href="/data/alice/first-study/">project</a>'
    # Act
    result = sanitise_text(text)
    # Assert
    assert result == text


def test_a_site_route_is_left_alone():
    # Arrange
    text = "open /apps/writer/?project=alice/first-study to retry"
    # Act
    result = sanitise_text(text)
    # Assert
    assert result == text


def test_a_short_top_level_path_is_left_alone():
    # Arrange
    text = "nothing under /tmp"
    # Act
    result = sanitise_text(text)
    # Assert
    assert result == text


# --- through the middleware stack -------------------------------------------


def test_a_json_500_does_not_show_the_server_path():
    # Arrange
    url = "/json-500/"
    # Act
    response = _get(url)
    # Assert
    assert "/app/data" not in response.content.decode()


def test_a_json_500_keeps_the_project_relative_part():
    # Arrange
    url = "/json-500/"
    # Act
    response = _get(url)
    # Assert
    assert response.json()["error"] == (
        "recipe data file not found: figures/plot_data/plot_000_x.csv"
    )


def test_a_json_400_does_not_show_the_library_path():
    # Arrange
    url = "/json-400/"
    # Act
    response = _get(url)
    # Assert
    assert "site-packages" not in response.content.decode()


def test_an_html_500_does_not_show_the_host_path():
    # Arrange
    url = "/html-500/"
    # Act
    response = _get(url, accept="text/html")
    # Assert
    assert "/home/" not in response.content.decode()


def test_a_drf_error_detail_does_not_show_the_server_path():
    # Arrange
    url = "/drf-missing/"
    # Act
    response = _get(url)
    # Assert
    assert "/app/data" not in response.content.decode()


def test_the_content_length_matches_the_new_body():
    # Arrange
    url = "/json-500/"
    # Act
    response = _get(url)
    # Assert
    assert int(response["Content-Length"]) == len(response.content)


def test_a_successful_answer_is_left_alone():
    # Arrange
    url = "/json-200/"
    # Act
    response = _get(url)
    # Assert
    assert response.json()["path"] == USER_FILE


def test_a_streamed_error_is_passed_through():
    # Arrange
    url = "/streamed-500/"
    # Act
    response = _get(url)
    # Assert
    assert response.status_code == 500


def test_the_full_path_stays_in_the_server_log(caplog):
    # Arrange
    url = "/json-500/"
    # Act
    with caplog.at_level(logging.WARNING, logger="config.error_path_sanitiser"):
        _get(url)
    # Assert
    assert USER_FILE in caplog.text


@pytest.fixture
def technical_pages_requested(settings):
    settings.DEBUG = True
    previous = os.environ.pop(TECHNICAL_PAGES_ENV, None)
    os.environ[TECHNICAL_PAGES_ENV] = "1"
    yield
    os.environ.pop(TECHNICAL_PAGES_ENV, None)
    if previous is not None:
        os.environ[TECHNICAL_PAGES_ENV] = previous


def test_a_developer_who_asked_for_technical_pages_sees_the_path(
    technical_pages_requested,
):
    # Arrange
    url = "/json-500/"
    # Act
    response = _get(url)
    # Assert
    assert USER_FILE in response.content.decode()
