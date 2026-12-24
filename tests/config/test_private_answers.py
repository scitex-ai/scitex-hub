"""An answer that does not say who may keep it is for the asking person only."""

import re
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.http import HttpResponse
from django.test import Client, RequestFactory

from config.security_headers import PrivateAnswersMiddleware

NGINX = Path(__file__).parents[2] / "deployment/docker/common/nginx/nginx_prod.conf"


def _through(**headers):
    def view(request):
        return HttpResponse(b"x", headers=headers)

    return PrivateAnswersMiddleware(view)(RequestFactory().get("/a.pdf"))


def test_an_answer_without_a_word_on_it_is_private():
    # Arrange
    said = {}
    # Act
    response = _through(**said)
    # Assert
    assert response["Cache-Control"] == "private, no-cache"


def test_what_a_view_says_itself_stays():
    # Arrange
    said = {"Cache-Control": "public, max-age=60"}
    # Act
    response = _through(**said)
    # Assert
    assert response["Cache-Control"] == "public, max-age=60"


@pytest.mark.django_db
def test_a_page_of_the_site_is_private():
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user("private-answers"))
    # Act
    response = client.get("/api/workspace/file-content/a.pdf?project_id=1&raw=true")
    # Assert
    assert "private" in response["Cache-Control"]


def test_the_production_front_has_the_rule_in_every_server():
    # Arrange
    text = NGINX.read_text(encoding="utf-8")
    # Act
    servers = re.split(r"\n    server \{\n", text)[1:]
    # Assert
    assert servers and all("$cache_unless_said always;" in s for s in servers)
