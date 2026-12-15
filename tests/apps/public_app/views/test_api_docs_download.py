"""The interface catalog download under /docs/web-api/scitex-hub-api-docs.<fmt>.

The ``.pdf`` address used to run pandoc and a LaTeX engine per request. The web
image ships neither, so every visitor got a 503 that was mailed to the admins.
The catalog is a JSON dump; Markdown is its only document format.
"""

from django.http import Http404
from django.test import RequestFactory
from django.urls import resolve

BASE = "/docs/web-api/scitex-hub-api-docs"


def _get(path, data=None):
    match = resolve(path)
    return match.func(RequestFactory().get(path, data or {}), **match.kwargs)


def test_pdf_address_redirects_permanently():
    # Arrange
    path = BASE + ".pdf"
    # Act
    response = _get(path)
    # Assert
    assert response.status_code == 301


def test_pdf_address_points_at_markdown_download():
    # Arrange
    path = BASE + ".pdf"
    # Act
    response = _get(path)
    # Assert
    assert response["Location"] == BASE + ".md"


def test_pdf_redirect_keeps_package_filter():
    # Arrange
    query = {"package": "scitex-io"}
    # Act
    response = _get(BASE + ".pdf", query)
    # Assert
    assert response["Location"] == BASE + ".md?package=scitex-io"


def test_markdown_download_answers_ok():
    # Arrange: positive control, the redirect target serves the catalog
    path = BASE + ".md"
    # Act
    response = _get(path)
    # Assert
    assert response.status_code == 200


def test_markdown_download_is_markdown():
    # Arrange
    path = BASE + ".md"
    # Act
    response = _get(path)
    # Assert
    assert response["Content-Type"].startswith("text/markdown")


def test_markdown_download_carries_the_catalog_heading():
    # Arrange
    path = BASE + ".md"
    # Act
    response = _get(path)
    # Assert
    assert b"# SciTeX interface provider catalog" in response.content


def test_unknown_format_is_not_found():
    # Arrange
    path = BASE + ".exe"
    # Act
    try:
        _get(path)
        outcome = "served"
    except Http404:
        outcome = "not found"
    # Assert
    assert outcome == "not found"
