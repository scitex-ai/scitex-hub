"""The SDK AppHeader "API" action: only on pages with operations (API-P003).

The host stamps ``data-stx-api-docs-url`` from the dispatcher: the section
of the page's first operation, or an EMPTY value (the SDK then shows no
action), so the button never points to an empty page.
"""

import pytest
from django.http import HttpResponse
from django.test import RequestFactory

from apps.infra.public_app.services import api_catalog
from apps.infra.workspace_app._api_docs_metadata import (
    API_DOCS_HEADER,
    inject_api_docs_metadata,
    stamp_module_docs_response,
)

HTML = "<html><head></head><body><div data-stx-app-header></div></body></html>"

pytestmark = pytest.mark.django_db


def _stamp(path):
    response = HttpResponse(HTML)
    response["Content-Length"] = str(len(response.content))
    response["ETag"] = "old"
    inject_api_docs_metadata(RequestFactory().get(path), response)
    return response


def test_a_page_with_operations_links_to_its_section():
    # Arrange
    expected = api_catalog.page_docs_url("/apps/my-projects/")
    # Act
    response = _stamp("/apps/my-projects/?project=private-selection")
    # Assert
    assert f'data-stx-api-docs-url="{expected}"'.encode() in response.content


def test_the_section_link_has_the_skills_shape():
    # Arrange
    path = "/apps/my-projects/"
    # Act
    href = api_catalog.page_docs_url(path)
    # Assert
    assert href == "/docs/api/scitex-hub/"


def test_a_page_without_operations_is_stamped_empty():
    # Arrange
    path = "/apps/tools/"
    # Act
    response = _stamp(path)
    # Assert
    assert b'data-stx-api-docs-url=""' in response.content


def test_a_page_outside_every_app_is_stamped_empty():
    # Arrange
    path = "/docs/web-api/"
    # Act
    response = _stamp(path)
    # Assert
    assert b'data-stx-api-docs-url=""' in response.content


def test_the_query_string_never_reaches_the_page():
    # Arrange
    path = "/apps/my-projects/?project=private-selection"
    # Act
    response = _stamp(path)
    # Assert
    assert b"private-selection" not in response.content


def test_length_and_etag_follow_the_rewrite():
    # Arrange
    path = "/apps/my-projects/"
    # Act
    response = _stamp(path)
    # Assert
    assert (int(response["Content-Length"]), response.get("ETag")) == (
        len(response.content),
        None,
    )


def test_fragment_and_non_html_are_not_rewritten():
    # Arrange
    request = RequestFactory().get("/apps/my-projects/")
    fragment = HttpResponse("<section>fragment</section>")
    data = HttpResponse('{"ok":true}', content_type="application/json")
    # Act
    inject_api_docs_metadata(request, fragment)
    inject_api_docs_metadata(request, data)
    # Assert
    assert (fragment.content, data.content) == (
        b"<section>fragment</section>",
        b'{"ok":true}',
    )


def test_a_module_fragment_carries_its_docs_url_in_a_header():
    # Arrange
    from types import SimpleNamespace

    module = SimpleNamespace(get_url=lambda: "/apps/files/")
    # Act
    result = stamp_module_docs_response(HttpResponse("<section/>"), module)
    # Assert
    assert result[API_DOCS_HEADER] == "/docs/api/scitex-hub/"


def test_a_module_fragment_without_operations_carries_an_empty_header():
    # Arrange
    from types import SimpleNamespace

    module = SimpleNamespace(get_url=lambda: "/apps/tools/")
    # Act
    result = stamp_module_docs_response(HttpResponse("<section/>"), module)
    # Assert
    assert result[API_DOCS_HEADER] == ""
