"""A Sphinx package root requested without a trailing slash.

``/apps/docs/sphinx/<pkg>`` used to fall through to the generic
``<module>/<page>`` route as module="sphinx", which resolves to no
documentation and answers 503 (and emails the admins on every request).
It must redirect to the package root route instead.
"""

from django.test import RequestFactory
from django.urls import resolve

ROOT = "/apps/docs/sphinx/example-package"


def _get(path, data=None):
    match = resolve(path)
    return match.func(RequestFactory().get(path, data or {}), **match.kwargs)


def test_root_without_slash_resolves_to_redirect_route():
    # Arrange
    path = ROOT
    # Act
    match = resolve(path)
    # Assert
    assert match.url_name == "sphinx_raw_root"


def test_root_without_slash_answers_permanent_redirect():
    # Arrange
    path = ROOT
    # Act
    response = _get(path)
    # Assert
    assert response.status_code == 301


def test_redirect_points_at_package_root_with_slash():
    # Arrange
    path = ROOT
    # Act
    response = _get(path)
    # Assert
    assert response["Location"] == ROOT + "/"


def test_redirect_keeps_query_string():
    # Arrange
    query = {"v": "1"}
    # Act
    response = _get(ROOT, query)
    # Assert
    assert response["Location"] == ROOT + "/?v=1"


def test_redirect_target_is_the_package_root_route():
    # Arrange: positive control, the slash form keeps its own route
    path = ROOT + "/"
    # Act
    match = resolve(path)
    # Assert
    assert match.url_name == "sphinx_raw"


def test_sphinx_page_route_is_unchanged():
    # Arrange
    path = ROOT + "/index.html"
    # Act
    match = resolve(path)
    # Assert
    assert match.url_name == "sphinx_raw_page"


def test_generic_page_route_still_serves_other_modules():
    # Arrange
    path = "/apps/docs/python/_static/pygments.css"
    # Act
    match = resolve(path)
    # Assert
    assert match.url_name == "page"
