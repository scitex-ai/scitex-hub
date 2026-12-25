"""What an engineer with an own AI met on the second walk (2026-12-25), over HTTP."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.hub_api._outbound import INSIDE, without_places
from apps.infra.hub_api._paper_years import kept
from apps.infra.workspace_app import capabilities

pytestmark = pytest.mark.django_db

PRICES = "/api/v1/hub/prices"
JAPANESE = {"HTTP_ACCEPT_LANGUAGE": "ja,en;q=0.5"}


@pytest.fixture
def key():
    cache.clear()
    user = User.objects.create_user("second-walk")
    _row, raw = APIKey.create_key(user, "outside", scopes=["*"])
    return raw


def _mcp(raw: str, name: str, arguments: dict):
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    return Client().post(
        "/api/v1/mcp",
        json.dumps(message),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )


# ------------------------------------------------------------------- 6, keys
def test_a_call_without_its_id_names_the_missing_argument(key):
    # Arrange
    arguments = {"project": "second-walk/lab"}
    # Act
    said = _mcp(key, "hub_files_get", arguments).json()["result"]
    # Assert
    assert (
        said["isError"],
        said["structuredContent"]["code"],
        said["structuredContent"]["detail"],
        said["structuredContent"]["fault"],
        json.loads(said["content"][0]["text"])["code"],
    ) == (
        True,
        "api.missing_parameter",
        "missing required parameter(s): file_id",
        "caller",
        "api.missing_parameter",
    )


def test_a_mistyped_key_is_told_where_keys_are_made(key):
    # Arrange
    mistyped = key[:-1] + ("a" if key[-1] != "a" else "b")
    # Act
    response = _mcp(mistyped, "hub_projects_list", {})
    # Assert
    assert (
        response.status_code,
        "/accounts/settings/api-keys/" in response.json()["detail"],
        "WWW-Authenticate" in response,
    ) == (401, True, True)


# -------------------------------------------------------------------- 3, cost
def test_a_free_account_has_not_reached_a_cap(key):
    # Arrange
    headers = {"HTTP_AUTHORIZATION": f"Bearer {key}"}
    # Act
    data = Client().get("/api/v1/hub/credits/me", **headers).json()["data"]
    # Assert
    assert data["spend_cap"]["cap_reached"] is False


@pytest.mark.parametrize("usage, reached", [("0.50", False), ("1.50", True)])
def test_a_cap_is_reached_when_it_stops_calls(key, usage, reached):
    # Arrange
    from apps.infra.spend_app.credits import ledger
    from apps.infra.spend_app.models import SpendControl
    from apps.infra.spend_app.services import spend_cap

    from .test_spend_caps import _monthly_plan, _subscribe

    user = User.objects.get(username="second-walk")
    _subscribe(user)
    SpendControl.objects.create(user=user, monthly_cap_usd=Decimal("1.00"))
    ledger.debit(user, Decimal(usage), idempotency_key="second-walk")
    # Act
    with _monthly_plan():
        said = spend_cap.cap_reached(user)
    # Assert
    assert said is reached


@pytest.mark.parametrize("approved", [False, True])
def test_the_pages_say_what_calls_cost_only_when_the_words_are_approved(key, approved):
    # Arrange
    client = Client()
    client.force_login(User.objects.get(username="second-walk"))
    addresses = ("/accounts/settings/api-keys/", "/docs/web-api/", "/llms.txt")
    # Act
    with override_settings(MONEY_TEXTS_V2_ENABLED=approved):
        pages = [client.get(a, follow=True).content.decode() for a in addresses]
    # Assert
    assert [
        (
            "Calls are paid from your credit" in page,
            "registers results. Nothing in your account." in page
            or "only limits are the rate" in page,
        )
        for page in (" ".join(page.split()) for page in pages)
    ] == [(approved, not approved)] * 3


@pytest.mark.parametrize(
    "language, said",
    [
        ("en", "registers results. Nothing in your account."),
        ("ja", "結果の登録ができます。アカウントの操作はできません。"),
    ],
)
def test_the_assistant_key_promises_nothing_about_money(key, language, said):
    """The key may calculate, and that is booked against the credit."""
    # Arrange
    from django.utils import translation

    from apps.infra.accounts_app.services.api_key_scope_choices import access_choices

    user = User.objects.get(username="second-walk")
    # Act
    with override_settings(MONEY_TEXTS_V2_ENABLED=False), translation.override(language):
        words = {choice.id: choice.detail for choice in access_choices(user)}
    # Assert
    assert words["assistant"].endswith(said)


def test_no_money_sentence_is_shown_unless_somebody_switches_it_on():
    # Arrange
    from apps.infra.spend_app.credits import in_words

    # Act
    said = (in_words.calls_use_credit(), in_words.cap_comes_on_top())
    # Assert
    assert said == ("", "")


@pytest.mark.parametrize("approved", [False, True])
def test_the_short_text_for_agents_has_the_cost_line_only_when_approved(approved):
    # Arrange
    line = "- Cost:"
    # Act
    with override_settings(MONEY_TEXTS_V2_ENABLED=approved):
        text = Client().get("/llms.txt").content.decode()
    # Assert
    assert (line in text) is approved


@pytest.mark.parametrize("approved", [False, True])
@pytest.mark.parametrize("language", ["en", "ja"])
def test_spend_controls_explains_the_cap_only_when_approved(approved, language):
    # Arrange
    from .test_spend_caps import _subscribe

    user = User.objects.create_user("cap-page")
    _subscribe(user)
    client = Client()
    client.force_login(user)
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
    # Act
    with override_settings(MONEY_TEXTS_V2_ENABLED=approved):
        page = client.get("/accounts/settings/spend/").content.decode()
    # Assert
    assert ('data-spend-section="cap"' in page, 'data-spend-cap="on-top"' in page) == (
        True,
        approved,
    )


# --------------------------------------------------------------- the language
@override_settings(SCITEX_HUB_DEFAULT_LANGUAGE="ja")
@pytest.mark.parametrize("headers, japanese", [({}, False), (JAPANESE, True)])
def test_the_api_answers_in_the_language_it_is_asked_in(headers, japanese):
    # Arrange
    client = Client()
    # Act
    rows = client.get(PRICES, **headers).json()["data"]
    names = " ".join(row.get("name") or "" for row in rows)
    # Assert
    assert names.isascii() is not japanese


@override_settings(SCITEX_HUB_DEFAULT_LANGUAGE="ja")
def test_a_page_of_this_site_gets_the_language_of_the_site():
    # Arrange
    headers = {"HTTP_SEC_FETCH_SITE": "same-origin", "HTTP_ACCEPT_LANGUAGE": "en"}
    # Act
    rows = Client().get(PRICES, **headers).json()["data"]
    # Assert
    assert " ".join(row.get("name") or "" for row in rows).isascii() is False


# ------------------------------------------------------------ 7, capabilities
def test_a_lower_level_than_asked_is_explained():
    # Arrange
    name = next(r["id"] for r in capabilities.package_rows(0))
    # Act
    with override_settings(SCITEX_HUB_CAPABILITIES_PACKAGES=()):
        response = Client().get(f"/api/v1/hub/capabilities/{name}?level=2")
    data = response.json()["data"]
    # Assert
    assert (data["level"], "one line" in data["level_note"]) == (0, True)


def test_a_long_line_is_cut_at_a_word():
    # Arrange
    text = "word " * 60
    # Act
    line = capabilities._clean(text, 200)
    # Assert
    assert (len(line) <= 200, line.endswith("word…")) == (True, True)


# ------------------------------------------------------------- inner addresses
@pytest.mark.parametrize(
    "value, shown",
    [
        ("http://gitea:3000/me/lab/commit/abc", None),
        ("see http://gitea:3000/me/lab now", f"see {INSIDE} now"),
        ("http://127.0.0.1:3000/x/y", None),
        ("https://git.example.org/me/lab", "https://git.example.org/me/lab"),
    ],
)
def test_an_address_inside_this_service_is_not_in_a_claims_answer(value, shown):
    # Arrange
    body = {"git": {"commit_url": value}}
    # Act
    answer = without_places(body)
    # Assert
    assert answer == {"git": {"commit_url": shown}}


# -------------------------------------------------------------------- 1, years
@pytest.mark.parametrize(
    "asked, years",
    [
        ({"year_min": 2020}, [2020, "2024", None]),
        ({"year_max": "2019"}, [1999, None]),
        ({"year_min": "2020", "year_max": "2020"}, [2020, None]),
        ({}, [1999, 2020, "2024", None]),
    ],
)
def test_the_papers_are_of_the_years_asked_for(asked, years):
    # Arrange
    body = {"data": [{"year": y} for y in (1999, 2020, "2024", None)]}
    # Act
    papers = kept(body, asked)["data"]
    # Assert
    assert [paper["year"] for paper in papers] == years


# ------------------------------------------------------------ files and upload
def test_an_upload_says_what_comes_next(key, tmp_path):
    # Arrange
    from apps.infra.hub_api import _transfer
    from apps.infra.project_app.models import Project

    user = User.objects.get(username="second-walk")
    project = Project.objects.create(name="lab", slug="lab", owner=user)
    # Act
    said = _transfer.upload_token(project, "a.csv", user, 3, "replace")
    # Assert
    assert (
        said["next"].startswith("PUT"),
        settings.SITE_URL in said["upload_url"],
    ) == (
        True,
        True,
    )


def test_every_call_that_takes_a_file_id_explains_it():
    # Arrange
    from apps.infra.hub_api._files import operations

    taking = [op for op in operations() if op.id_param]
    # Act
    silent = [op.operation_id for op in taking if "data~raw.csv" not in op.summary]
    # Assert
    assert (len(taking) >= 6, silent) == (True, [])


# EOF
