"""What a restricted destination is told, sent, and cannot be reached by.

The notice before the first message, the fields of a request, the flags of a
model listed twice, and the Hub's routes. Real endpoints and provider server.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import get_resolver, reverse

from apps.infra.llm_app.assistant import destinations
from tests.apps.llm_app.restricted_destination import (
    HeldProvider,
    approve,
    destination,
    post,
    signed_in,
    turn_records,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)
from tests.apps.llm_app.test_assistant_turn_records import (
    _figure_replies,
    _tool_turn,
)

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def person():
    return User.objects.create_user("recorded-person")


# --- the user is told before sending ----------------------------------------------


def test_the_pane_is_given_the_notice_of_a_recording_destination(person):
    # Arrange
    client = signed_in(person)
    # Act
    with HeldProvider() as provider, destination(provider.base, record_turns=True):
        rows = client.get(reverse("llm_app:api_current_model")).json()["destinations"]
    # Assert
    assert rows[-1]["record_notice"] == (
        "What you send to this AI and what it returns are recorded, and SciTeX "
        "staff can read them. The records are kept for one year from each use, "
        "even if you delete your account, and are then deleted together with "
        "those messages in your conversation. Files saved in your project are "
        "yours and are not part of this."
    )


def test_the_notice_is_in_the_persons_language(person, compiled_catalogs):
    # Arrange
    client = signed_in(person)
    client.cookies["django_language"] = "ja"
    # Act
    with HeldProvider() as provider, destination(provider.base, record_turns=True):
        rows = client.get(reverse("llm_app:api_current_model")).json()["destinations"]
    # Assert
    assert rows[-1]["record_notice"] == (
        "このAIに入力した内容とAIの出力は記録され、SciTeXのスタッフが閲覧できます。"
        "記録は利用ごとに1年間保管し、アカウントを削除してもその期間は残ります。"
        "その後、会話履歴の該当メッセージとともに自動的に削除します。"
        "プロジェクトに保存されたファイルはご自身のもので、"
        "この記録や削除の対象ではありません。"
    )


@override_settings(SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS=90)
def test_the_notice_names_the_period_that_is_set():
    # Arrange
    from apps.infra.llm_app.turn_retention import record_notice

    # Act
    notice = record_notice()
    # Assert
    assert "kept for 90 days" in notice


def test_a_record_names_who_approved_the_use(person):
    # Arrange
    client = signed_in(person)
    flags = {"record_turns": True, "requires_approval": True, "tools": False}
    # Act
    with HeldProvider() as provider, destination(provider.base, **flags) as chosen:
        approve(person, chosen)
        _stream(post(client, chosen))
    # Assert
    record = turn_records().get()
    assert (record.approved_by, record.approved_at is not None) == (
        "reviewer-of-recorded-person",
        True,
    )


def test_nothing_is_sent_until_the_notice_was_shown(person):
    # Arrange: a page opened before recording was switched on.
    client = signed_in(person)
    # Act
    with HeldProvider() as provider:
        with destination(provider.base, record_turns=True) as chosen:
            answer = post(client, chosen, record_notice_shown=False)
    # Assert
    assert (answer.status_code, answer.json()["category"], provider.requests) == (
        409,
        "record_notice",
        [],
    )


# --- one model listed twice ---------------------------------------------------------


def test_a_flag_also_covers_the_same_model_listed_as_the_default(
    person, default_destination
):
    # Arrange
    with HeldProvider() as provider:
        default_destination(provider.base, model="restricted-model")
        # Act
        with destination(provider.base, record_turns=True):
            flags = [e.record_turns for e in destinations.catalog(person)]
    # Assert
    assert flags == [True, True]


def test_a_flag_that_is_not_true_or_false_leaves_the_entry_out(person):
    # Arrange
    flagged = {
        "provider": "Campus",
        "model": "m",
        "api_base": "http://127.0.0.1:9/v1",
        "record_turns": "yes",
    }
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps([flagged])):
        models = [e.model for e in destinations.catalog(person)]
    # Assert
    assert "m" not in models


# --- the context meter ------------------------------------------------------------------


@pytest.mark.parametrize("tools", [True, False])
def test_a_recorded_turn_still_reports_its_context_usage(demo_app, tools):
    # Arrange: the meter and the recorder follow the same requests.
    replies = _figure_replies()
    # Act
    with _Provider(replies) as provider:
        events, _user = _tool_turn(demo_app, provider, "metered-owner", tools=tools)
    # Assert
    measured = [e["used"] > 0 for e in events if e["type"] == "context_usage"]
    assert (any(measured), turn_records().get().status) == (True, "completed")


# --- nothing the model server would log -----------------------------------------------


@pytest.mark.parametrize("tools", [True, False])
def test_a_request_carries_no_setting_the_model_server_logs(demo_app, tools):
    # Arrange: vLLM logs sampling settings (response_format and other guided or
    # structured output, stop), never messages: they must not carry content.
    allowed = {
        "model",
        "messages",
        "tools",
        "tool_choice",
        "max_tokens",
        "temperature",
        "stream",
    }
    # Act
    with _Provider(_figure_replies()) as provider:
        _tool_turn(demo_app, provider, "fields-owner", tools=tools)
    # Assert
    assert {name for r in provider.requests for name in r["body"]} <= allowed


# --- no other way to a destination ----------------------------------------------------


def _views(patterns):
    for item in patterns:
        if hasattr(item, "url_patterns"):
            yield from _views(item.url_patterns)
        else:
            yield item.callback


def test_no_mounted_route_is_the_sdks_own_chat_view():
    # Arrange: that view sends to SCITEX_APP_LLM_* with no record or approval.
    views = list(_views(get_resolver().url_patterns))
    # Act
    direct = [
        view.__name__
        for view in views
        if getattr(view, "__module__", "").startswith(
            ("scitex_sdk.app._chat", "scitex_app._chat")
        )
    ]
    # Assert
    assert (len(views) > 100, direct) == (True, [])


# EOF
