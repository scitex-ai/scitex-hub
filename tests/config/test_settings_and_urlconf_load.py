"""The settings and the whole URLconf load against the declared dependency set.

CI installs hub with its declared extras from the package index, so these tests
fail when hub references a module that no released version of a sibling
package provides: a middleware path in ``MIDDLEWARE``, a mounted plugin's URL
module, or any include() the URLconf pulls in. A deploy must never be the first
place that mismatch shows up (dev 2026-11-28: a boot-time import error was
reported for ``scitex_sdk.ui.middleware`` and ``scitex_dataset._rest._handlers``).
"""

from importlib import import_module

import pytest
from django.conf import settings
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils.module_loading import import_string


def _patterns(resolver):
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            yield from _patterns(entry)
        else:
            yield entry


@pytest.mark.parametrize("path", list(settings.MIDDLEWARE))
def test_every_configured_middleware_imports(path):
    # Arrange
    # Act
    middleware = import_string(path)
    # Assert
    assert callable(middleware)


def test_the_root_urlconf_imports():
    # Arrange
    # Act
    module = import_module(settings.ROOT_URLCONF)
    # Assert
    assert hasattr(module, "urlpatterns")


def test_every_included_url_module_resolves_to_patterns():
    # Arrange
    resolver = get_resolver()
    # Act
    patterns = list(_patterns(resolver))
    # Assert
    assert patterns and all(isinstance(p, URLPattern) for p in patterns)
