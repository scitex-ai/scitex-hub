"""The header search finds an app by what it is for, not only by its name.

Journey pass 1 (2026-12-06): searching "provenance" returned nothing, although
the Live Paper is where a claim is traced to its source.
"""

import pytest
from django.test import RequestFactory

from apps.infra.search_app.header_search import search_apps


@pytest.fixture
def request_for_user(db):
    from django.contrib.auth.models import User

    request = RequestFactory().get("/api/search/", {"q": "provenance"})
    request.user = User.objects.create_user(
        username="search-desc-user", password="search-desc-pw-1"
    )
    return request


def test_provenance_finds_the_live_paper(request_for_user):
    # Arrange
    query = "provenance"
    # Act
    urls = [result["url"] for result in search_apps(request_for_user, query)]
    # Assert
    assert any("/live-paper/" in url for url in urls), urls


def test_an_unrelated_word_finds_no_app(request_for_user):
    # Arrange
    query = "zzqx-no-such-app"
    # Act
    results = search_apps(request_for_user, query)
    # Assert
    assert results == []
