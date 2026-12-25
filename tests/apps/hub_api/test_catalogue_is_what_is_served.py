"""What the documents, the key form and MCP list is what the caller can use.

* the compute operations are offered only where the deployment runs jobs;
* an API kept to an audience is listed for, and answers, that audience only,
  over MCP as over REST;
* a key that is paused or expired is told so.
"""

from __future__ import annotations

import json
import os
import runpy
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.accounts_app.services.api_key_scope_choices import allowed_scopes
from apps.infra.public_app.services import api_catalog
from apps.workspace.apps_app.models import AppAudience

TIER = Path(__file__).resolve().parents[3] / "config/settings/settings_api_tier.py"
#: A real API of this Hub that ships in a package of its own.
KEPT = "clew"


@pytest.fixture(name="light_jobs")
def _light_jobs():
    """Set the deployment's switch, as its environment does; put it back after."""
    name = "SCITEX_HUB_LIGHT_JOBS_ENABLED"
    before = os.environ.get(name)

    def switch(value):
        os.environ[name] = value

    yield switch
    os.environ.pop(name, None)
    if before is not None:
        os.environ[name] = before


@pytest.mark.parametrize("switch, offered", [("", 0), ("true", 5)])
def test_compute_jobs_are_offered_only_where_they_run(light_jobs, switch, offered):
    # Arrange
    light_jobs(switch)
    # Act
    enabled = runpy.run_path(str(TIER))["SCITEX_API_ENABLED_OPERATIONS"]
    # Assert
    assert len([op for op in enabled if op.startswith("compute.")]) == offered


@pytest.fixture(name="people")
def _people(db):
    """``(inside, outside)`` of the audience of one API."""
    inside = User.objects.create_user("kept-inside")
    outside = User.objects.create_user("kept-outside")
    AppAudience.objects.create(app_name=KEPT).users.add(inside)
    return inside, outside


def _rpc(user, method, params=None):
    _row, raw = APIKey.create_key(user, "outside", scopes=["*"])
    return (
        Client()
        .post(
            "/api/v1/mcp",
            json.dumps(
                {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {raw}",
        )
        .json()
    )


def _listed_in(user) -> tuple:
    """Whether each surface lists the kept API for *user*."""
    tools = [t["name"] for t in _rpc(user, "tools/list")["result"]["tools"]]
    return (
        any(name.startswith(f"{KEPT}_") for name in tools),
        any(p["package"] == KEPT for p in api_catalog.packages(user)),
        any(scope.startswith(f"{KEPT}:") for scope in allowed_scopes(user)),
    )


def test_an_api_kept_to_an_audience_is_listed_for_it_only(people):
    # Arrange
    inside, outside = people
    # Act
    seen = _listed_in(inside), _listed_in(outside)
    # Assert
    assert seen == ((True,) * 3, (False,) * 3)


def test_the_public_text_does_not_name_an_api_kept_to_an_audience(people):
    # Arrange
    address = f"/api/v1/{KEPT}"
    # Act
    text = Client().get("/llms.txt").content.decode()
    # Assert
    assert ("/api/v1/hub" in text, address in text, f"`{KEPT}`" in text) == (
        True,
        False,
        False,
    )


def test_outside_the_audience_its_tool_does_not_exist(people):
    # Arrange
    _inside, outside = people
    call = {"name": f"{KEPT}_claims_list", "arguments": {}}
    # Act
    answer = _rpc(outside, "tools/call", call)
    # Assert
    assert answer["error"]["message"] == f"Unknown tool: {KEPT}_claims_list"


def test_the_address_rules_name_the_served_packages_only(db):
    # Arrange
    served = [p["package"] for p in api_catalog.packages()]
    # Act
    named = api_catalog.catalog()["grammar"]["packages"]
    # Assert
    assert named == served


@pytest.mark.parametrize(
    "change, code",
    [
        ({"is_active": False}, "api.key_paused"),
        ({"expires_at": timezone.now() - timedelta(days=1)}, "api.key_expired"),
        ({"key_hash": "0" * 64}, "api.unauthenticated"),
    ],
)
def test_a_key_that_no_longer_works_says_why(db, change, code):
    # Arrange
    user = User.objects.create_user("paused-key")
    row, raw = APIKey.create_key(user, "outside", scopes=["*:read"])
    APIKey.objects.filter(pk=row.pk).update(**change)
    # Act
    answer = Client().get("/api/v1/hub/users/me", HTTP_AUTHORIZATION=f"Bearer {raw}")
    # Assert
    assert (answer.status_code, answer.json()["code"]) == (401, code)


@pytest.mark.django_db
def test_the_public_text_does_not_ask_every_post_for_an_idempotency_key():
    # Arrange
    client = Client()
    # Act
    text = client.get("/llms.txt").content.decode()
    lines = {
        name: next(line for line in text.splitlines() if f"`{name}`)" in line)
        for name in ("figrecipe.figures.render", "hub.projects.create")
    }
    needs = [name for name, line in lines.items() if "Idempotency-Key" in line]
    # Assert
    assert ("every POST" in text, needs) == (False, ["hub.projects.create"])


@pytest.mark.django_db
def test_the_public_text_says_how_to_withdraw_a_key():
    # Arrange
    client = Client()
    # Act
    text = client.get("/llms.txt").content.decode()
    # Assert
    assert "Withdraw a key" in text
