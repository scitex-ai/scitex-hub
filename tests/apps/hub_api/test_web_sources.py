"""/api/v1/hub/web-sources: a kept page over HTTP, and its card in the AI pane.

Real users, project, API keys and files. No page is fetched here: that is
tests/apps/project_app/services/test_web_sources.py; an address inside the
Hub's own network is refused by the real fetcher.
"""

import json
from datetime import datetime, timezone

import pytest
from django.contrib.auth.models import User
from django.test import Client, RequestFactory, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.llm_app.assistant import turn_texts
from apps.infra.llm_app.assistant.actions import ActionContext
from apps.infra.llm_app.assistant.hub_operations import hub_actions
from apps.infra.project_app.models import Project
from apps.infra.project_app.services import web_sources

API = "/api/v1/hub/web-sources"
TEXT = "Prices rose. " * 1000


@pytest.fixture
def lab(db, tmp_path):
    """``(client headers, project root)`` of a user's project."""
    owner = User.objects.create_user(username="web-owner")
    with override_settings(BASE_DIR=tmp_path):
        Project.objects.create(slug="lab", owner=owner, name="lab")
        root = tmp_path / "data" / "users" / "web-owner" / "proj" / "lab"
        root.mkdir(parents=True, exist_ok=True)
        _row, raw = APIKey.create_key(owner, "web", scopes=["hub:*:write", "hub:*:read"])
        yield {"HTTP_AUTHORIZATION": f"Bearer {raw}"}, root


def _keep(root):
    page = web_sources.Page(
        url="https://stats.example/prices",
        final_url="https://stats.example/prices",
        content_type="text/html",
        body=b"<p>x</p>",
        text=TEXT,
        retrieved_at=datetime(2026, 12, 22, tzinfo=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
    )
    return web_sources.keep(root, page).folder.rsplit("/", 1)[1]


def _get(auth, name, **params):
    return Client().get(f"{API}/{name}", {"project": "web-owner/lab", **params}, **auth)


def test_a_kept_page_is_read_in_parts(lab):
    # Arrange
    auth, root = lab
    name = _keep(root)
    # Act
    data = _get(auth, name, from_char=100, max_chars=50).json()["data"]
    # Assert
    assert (data["text"], data["next_char"], data["text_chars"]) == (
        TEXT[100:150],
        150,
        len(TEXT),
    )


@pytest.mark.parametrize("name", ["none", "..", ".hidden"])
def test_a_source_that_is_not_there_is_a_404(lab, name):
    # Arrange
    auth, root = lab
    _keep(root)
    # Act
    response = _get(auth, name)
    # Assert
    assert response.status_code == 404


def test_an_address_inside_the_network_is_refused(lab):
    # Arrange
    auth, _root = lab
    body = {"project": "web-owner/lab", "url": "http://127.0.0.1/"}
    # Act
    response = Client().post(
        API,
        json.dumps(body),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="w-1",
        **auth,
    )
    # Assert
    assert (response.status_code, response.json()["code"]) == (
        422,
        "hub.web_page_unreadable",
    )


@pytest.fixture
def create_action(lab):
    owner = User.objects.get(username="web-owner")
    request = RequestFactory().get("/")
    request.user = owner
    project = Project.objects.get(owner=owner)
    ctx = ActionContext(request=request, user=owner, project=project)
    found = {a.operation: a for a in hub_actions(ctx)}
    return found["hub.web-sources.create"]


def test_the_pane_asks_before_it_opens_an_address(create_action):
    # Arrange
    action = create_action
    # Act
    asks = action.needs_confirmation
    # Assert
    assert asks is True


@pytest.mark.parametrize("language", ["en", "ja"])
def test_the_card_shows_the_whole_address(create_action, language):
    # Arrange
    address = "https://stats.example/prices?q=" + "a" * 500
    # Act
    card = turn_texts.confirm_texts(create_action, "Read", language, {"url": address})
    # Assert
    assert card["question"].endswith("\n" + address)
