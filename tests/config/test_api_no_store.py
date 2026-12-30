"""Every /api/v1/ answer is ``Cache-Control: no-store`` (config/api_no_store.py).

Real requests through the real middleware stack; plus the middleware class run
directly against a real HttpResponse for the "already set" case, which no
current operation produces.
"""

from __future__ import annotations

import pytest
from django.http import HttpResponse
from django.test import Client, RequestFactory

from config.api_no_store import ApiNoStoreMiddleware

pytestmark = pytest.mark.django_db


def test_a_public_read_is_not_stored():
    # Arrange
    client = Client()
    # Act
    response = client.get("/api/v1/hub/changes")
    # Assert
    assert response["Cache-Control"] == "no-store"


def test_a_refused_token_creation_is_not_stored():
    # Arrange: hub.tokens.create answers with a one-time secret; the header is
    # set for the whole tree, so the refusal carries it like the success does.
    client = Client()
    # Act
    response = client.post("/api/v1/hub/tokens")
    # Assert
    assert (response.status_code, response["Cache-Control"]) == (401, "no-store")


def test_an_unknown_api_path_is_not_stored():
    # Arrange
    client = Client()
    # Act
    response = client.get("/api/v1/hub/no-such-resource")
    # Assert
    assert response["Cache-Control"] == "no-store"


def test_a_page_outside_the_api_is_left_alone():
    # Arrange
    client = Client()
    # Act
    response = client.get("/apps/tools/generate-password/")
    # Assert
    assert "no-store" not in response.get("Cache-Control", "")


def test_an_answer_with_its_own_cache_policy_keeps_it():
    # Arrange
    def view(request):
        response = HttpResponse("{}")
        response["Cache-Control"] = "public, max-age=60"
        return response

    request = RequestFactory().get("/api/v1/hub/changes")
    # Act
    response = ApiNoStoreMiddleware(view)(request)
    # Assert
    assert response["Cache-Control"] == "public, max-age=60"
