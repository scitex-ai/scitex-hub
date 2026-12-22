"""A mistake in the list of AI destinations closes the assistant, never opens it.

``"record_turns": "true"`` used to drop the restricted entry only, and the same
model stayed open to everybody as the default destination, unrecorded.
"""

import json
import logging

import pytest
from django.contrib.auth.models import User
from django.core.checks import run_checks
from django.test import override_settings
from django.urls import reverse

from apps.infra.llm_app.assistant import destinations
from tests.apps.llm_app.restricted_destination import (
    MODEL,
    HeldProvider,
    body,
    signed_in,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    default_destination,  # noqa: F401 (fixture)
)

pytestmark = pytest.mark.django_db(transaction=True)
RESTRICTED = {
    "label": "Restricted",
    "provider": "Campus",
    "model": MODEL,
    "record_turns": True,
    "requires_approval": True,
}


@pytest.fixture
def model(default_destination):  # noqa: F811
    """A model server, configured as the deployment's default destination too."""
    with HeldProvider("an answer") as provider:
        default_destination(provider.base, model=MODEL)
        yield provider


def _listed_as(raw):
    return override_settings(
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DESTINATIONS=raw,
    )


def _with(base, **mistake) -> str:
    good = {"provider": "Other", "model": "o", "api_base": base}
    return json.dumps([good, {**RESTRICTED, "api_base": base, **mistake}])


MISTAKES = [
    {"record_turns": "true"},
    {"requires_approval": 1},
    {"staff_only": "true"},
    {"tools": "yes"},
    {"requires_aproval": True},
    {"api_base": "not an address"},
]


@pytest.mark.parametrize("mistake", MISTAKES)
def test_one_invalid_entry_closes_every_destination(model, mistake):
    # Arrange
    raw = _with(model.base, **mistake)
    # Act
    with _listed_as(raw):
        served = destinations.configured_entries()
    # Assert
    assert served == []


@pytest.mark.parametrize("raw", ["[{", '{"model": "m"}', '"text"'])
def test_a_list_that_cannot_be_read_closes_every_destination(model, raw):
    # Arrange
    user = User.objects.create_user("unread-user")
    # Act
    with _listed_as(raw):
        served = destinations.catalog(user)
    # Assert
    assert served == []


def test_nothing_is_sent_to_the_default_after_a_mistake(model):
    # Arrange
    client = signed_in(User.objects.create_user("ordinary-typo"))
    with _listed_as("[]"):
        default = destinations.configured_default().id
    # Act
    with _listed_as(_with(model.base, record_turns="true")):
        answer = client.post(
            reverse("llm_app:api_chat_stream"),
            body(default),
            content_type="application/json",
        )
    # Assert
    assert (answer.status_code, model.requests) == (503, [])


def test_the_pane_says_why_there_is_no_ai(model):
    # Arrange
    client = signed_in(User.objects.create_user("told-user"))
    # Act
    with _listed_as(_with(model.base, record_turns="true")):
        answer = client.get(reverse("llm_app:api_current_model")).json()
    # Assert
    assert (answer["success"], answer["category"]) == (False, "configuration")


def test_the_log_names_the_entry_and_the_key(model, caplog):
    # Arrange
    raw = _with(model.base, record_turns="ture")
    destinations._LOGGED.clear()
    # Act
    with _listed_as(raw), caplog.at_level(logging.ERROR):
        destinations.configured_entries()
    # Assert
    assert "entry 2: record_turns must be true or false" in caplog.text


def test_a_system_check_reports_it_at_start(model):
    # Arrange
    raw = _with(model.base, requires_aproval=True)
    # Act
    with _listed_as(raw):
        found = [e.msg for e in run_checks() if e.id == "llm_app.E003"]
    # Assert
    assert found == [
        "SCITEX_HUB_ASSISTANT_DESTINATIONS is refused: "
        "entry 2: unknown key requires_aproval"
    ]


def test_a_correct_list_is_served_whole(model):
    # Arrange
    raw = _with(model.base)
    # Act
    with _listed_as(raw):
        served = [(e.model, e.record_turns) for e in destinations.configured_entries()]
    # Assert
    assert served == [(MODEL, True), ("o", False), (MODEL, True)]


# EOF
