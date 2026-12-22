"""Web pages and web search in the AI pane: offered, and asked about first.

Real users, project, grades files and scitex-web's own operations. Nothing is
fetched or searched here: that is scitex-web's own test suite.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client, RequestFactory, override_settings
from django.utils import translation

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.integrations_app.web_search_key import remove_key, save_key
from apps.infra.llm_app.assistant import turn_texts
from apps.infra.llm_app.assistant.actions import ActionContext
from apps.infra.llm_app.assistant.step_events import returned_urls
from apps.infra.llm_app.assistant.user_notes import USER_NOTE
from apps.infra.llm_app.assistant.web_operations import web_actions
from apps.infra.project_app.models import Project

KEY = "test-key-0123456789"


@pytest.fixture
def lab(db, tmp_path):
    """A user with an own search key, and their project."""
    owner = User.objects.create_user(username="web-owner")
    save_key(owner, KEY)
    with override_settings(BASE_DIR=tmp_path):
        project = Project.objects.create(slug="lab", owner=owner, name="lab")
        root = tmp_path / "data" / "users" / "web-owner" / "proj" / "lab"
        root.mkdir(parents=True, exist_ok=True)
        (root / "note.md").write_text("x")
        yield {"owner": owner, "project": project, "root": root}


def _offered(lab) -> dict:
    request = RequestFactory().get("/")
    request.user = lab["owner"]
    ctx = ActionContext(request=request, user=lab["owner"], project=lab["project"])
    return {action.operation: action for action in web_actions(ctx)}


def test_the_pane_offers_reading_and_searching(lab):
    # Arrange
    # Act
    offered = set(_offered(lab))
    # Assert
    assert offered == {"web.searches.create", "web.sources.create", "web.sources.get"}


def test_without_a_key_the_search_names_the_settings_page(lab):
    # Arrange
    remove_key(lab["owner"])
    action = _offered(lab)["web.searches.create"]
    request = RequestFactory().get("/")
    request.user = lab["owner"]
    request.session = {}
    request._dont_enforce_csrf_checks = True  # as Django's own test client
    ctx = ActionContext(request=request, user=lab["owner"], project=lab["project"])
    # Act
    result = action.run(ctx, {"query": "消費者物価"})
    # Assert
    assert (action.needs_confirmation, returned_urls(result.data)) == (
        False,
        ["http://testserver/accounts/settings/mcp-tools/#web-search"],
    )


@pytest.mark.parametrize(
    "language, words", [("en", "Add your key"), ("ja", "設定でご自身のキーを")]
)
def test_without_a_key_the_user_is_told_where_to_put_one(lab, language, words):
    # Arrange
    remove_key(lab["owner"])
    request = RequestFactory().get("/")
    request.user = lab["owner"]
    request.session = {}
    request._dont_enforce_csrf_checks = True  # as Django's own test client
    ctx = ActionContext(request=request, user=lab["owner"], project=lab["project"])
    # Act
    with translation.override(language):
        note = _offered(lab)["web.searches.create"].run(ctx, {"q": "x"}).data.get(
            USER_NOTE, ""
        )
    # Assert
    assert (words in note, "/accounts/settings/mcp-tools/#web-search" in note) == (
        True,
        True,
    )


@pytest.mark.parametrize(
    "operation, asks", [("web.sources.create", True), ("web.sources.get", False)]
)
def test_opening_an_address_is_asked_about(lab, operation, asks):
    # Arrange
    action = _offered(lab)[operation]
    # Act
    needs = action.needs_confirmation
    # Assert
    assert needs is asks


@pytest.mark.parametrize(
    "rules, asks",
    [
        ("", True),
        ("grades:\n  - {path: '*', grade: public}\n", False),
        (
            "grades:\n  - {path: '*', grade: public}\n"
            "  - {path: note.md, grade: internal}\n",
            True,
        ),
        ("grades: broken", True),
    ],
    ids=["no grades", "all public", "one internal file", "unreadable grades"],
)
def test_a_search_is_asked_about_unless_everything_is_public(lab, rules, asks):
    # Arrange
    if rules:
        (lab["root"] / ".scitex").mkdir(exist_ok=True)
        (lab["root"] / ".scitex" / "grades.yaml").write_text(rules)
    # Act
    action = _offered(lab)["web.searches.create"]
    # Assert
    assert action.needs_confirmation is asks


@pytest.mark.parametrize("language", ["en", "ja"])
@pytest.mark.parametrize(
    "operation, name, sent",
    [
        ("web.sources.create", "url", "https://stats.example/?q=" + "a" * 500),
        ("web.searches.create", "query", "消費者物価 11月"),
    ],
)
def test_the_card_shows_exactly_what_is_sent(lab, language, operation, name, sent):
    # Arrange
    action = _offered(lab)[operation]
    # Act
    card = turn_texts.confirm_texts(action, "Step", language, {name: sent})
    # Assert
    assert card["question"].endswith("\n" + sent)


def test_the_hub_serves_the_operation_over_rest(lab):
    # Arrange
    _row, raw = APIKey.create_key(lab["owner"], "web", scopes=["web:*:write"])
    body = {"project": "web-owner/lab", "url": "http://127.0.0.1/"}
    # Act
    response = Client().post(
        "/api/v1/web/sources",
        json.dumps(body),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="w-1",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    # Assert
    assert (response.status_code, response.json()["code"]) == (
        422,
        "web.page_unreadable",
    )
