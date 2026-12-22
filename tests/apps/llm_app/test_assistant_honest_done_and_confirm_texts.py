"""A reply never says "done" for an action no tool ran; a confirm card says what
the operation really does.

Defect 1 (dev end-to-end run, 2026-12-22): asked 「アンケートを集計して」, the
model called no tool (1.6 s) and answered 「集計が完了しました…有効回答は5件」,
copied from an earlier answer in the history. Now the rules say results come
only from this turn's tools, and on a turn that offered tools and called none,
a reply claiming an action was done is replaced by one honest line.

Defect 2 (dev settings): ``set-grade`` is in SCITEX_HUB_ASSISTANT_EXPOSING_VERBS
only to get a confirm card, and the card said the result becomes visible to
others. The question now follows the operation's verb.

Real pieces: the real test plugin (conftest ``demo_app``), a real plugin built
here for the confirm texts, real users and projects, Django's test client, and
a local OpenAI-compatible HTTP server standing in for the provider.
"""

import pytest
from django.test import Client, override_settings
from scitex_sdk.app.api_ops import ApiOperation, build_plugin

from apps.infra.accounts_app.models import UserProfile
from apps.infra.llm_app.assistant.app_operations import plugin_actions
from apps.infra.llm_app.assistant.reply_check import NO_TOOL_CLAIM, claims_done
from apps.infra.llm_app.assistant.turn import ACTION_RULES, confirm_texts
from apps.infra.llm_app.models import AssistantStep
from tests.apps.llm_app.test_assistant_app_operations import (
    GENERATE,
    _call,
    _user_project,
)
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike, _turn

HONEST_JA = (
    "この返事では操作を実行していません（道具を呼んでいません）。"
    "実行するにはもう一度お願いします"
)
CLAIM_JA = "集計が完了しました。有効回答は5件です。"


def _chunks(events) -> list[str]:
    return [e.get("text") for e in events if e["type"] == "chunk"]


def _ask_in_japanese(demo_app, default_destination, username, replies):
    """One pane turn in Japanese on the demo app page; (events, provider)."""
    user, _project, _root = _user_project(demo_app, username)
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        client.cookies["django_language"] = "ja"
        events = _turn(client, "アンケートを集計して", f"{username}/survey")
    return events, provider, user


# --- 1. "done" without a tool ----------------------------------------------


@pytest.mark.django_db(transaction=True)
@override_settings(LANGUAGE_CODE="en")
@pytest.mark.guards(defect="「集計が完了しました」 claimed with no tool called")
def test_a_done_claim_with_no_tool_called_shows_the_honest_line(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange
    # The model repeats its claim through the finish gate's continuations.
    replies = [{"content": CLAIM_JA}] * 3

    # Act
    events, _provider, _user = _ask_in_japanese(
        demo_app, default_destination, "claim-no-tool", replies
    )

    # Assert
    assert _chunks(events) == [HONEST_JA]


@pytest.mark.django_db(transaction=True)
@override_settings(LANGUAGE_CODE="en")
def test_a_done_claim_with_no_tool_called_is_logged_as_a_check_step(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange
    # The model repeats its claim through the finish gate's continuations.
    replies = [{"content": CLAIM_JA}] * 3

    # Act
    _events, _provider, user = _ask_in_japanese(
        demo_app, default_destination, "claim-logged", replies
    )

    # Assert
    logged = AssistantStep.objects.filter(
        user=user, kind=AssistantStep.KIND_CHECK, name=NO_TOOL_CLAIM
    ).values_list("status", flat=True)
    assert list(logged) == ["replaced"]


@pytest.mark.django_db(transaction=True)
@override_settings(LANGUAGE_CODE="en")
def test_a_done_claim_after_a_tool_call_is_shown_as_is(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "Q"})]},
        {"content": CLAIM_JA},
    ]

    # Act
    events, _provider, _user = _ask_in_japanese(
        demo_app, default_destination, "claim-with-tool", replies
    )

    # Assert
    assert _chunks(events) == [CLAIM_JA]


@pytest.mark.django_db(transaction=True)
@override_settings(LANGUAGE_CODE="en")
def test_a_plain_answer_with_no_tool_called_is_untouched(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange
    answer = "集計するには、対象のアンケートのファイル名を教えてください。"
    replies = [{"content": answer}]

    # Act
    events, _provider, _user = _ask_in_japanese(
        demo_app, default_destination, "plain-answer", replies
    )

    # Assert
    assert _chunks(events) == [answer]


@pytest.mark.django_db(transaction=True)
@override_settings(LANGUAGE_CODE="en")
def test_a_done_claim_on_a_turn_with_no_tools_offered_is_untouched(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange: chat only - the turn offers the model no tools.
    user, _project, _root = _user_project(demo_app, "claim-chat-only")
    UserProfile.objects.update_or_create(
        user=user, defaults={"assistant_chat_only": True}
    )
    with _GroqLike([{"content": CLAIM_JA}]) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        client.cookies["django_language"] = "ja"

        # Act
        events = _turn(client, "アンケートを集計して", "claim-chat-only/survey")

    # Assert
    assert "".join(_chunks(events)) == CLAIM_JA


@pytest.mark.django_db(transaction=True)
@override_settings(LANGUAGE_CODE="en")
def test_the_rules_sent_with_a_tool_turn_say_results_come_from_this_turns_tools(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange
    replies = [{"content": "?"}]

    # Act
    _events, provider, _user = _ask_in_japanese(
        demo_app, default_destination, "rules-sent", replies
    )

    # Assert
    system = provider.requests[0]["messages"][0]["content"]
    assert "only from a tool result you got in THIS answer" in system


def test_the_rules_say_earlier_answers_are_not_results():
    # Arrange
    rules = " ".join(ACTION_RULES)

    # Act
    said = "Earlier answers in the conversation are not results" in rules

    # Assert
    assert said is True


def test_an_english_first_person_claim_counts_as_done():
    # Arrange
    text = "I've created the report and saved it."

    # Act
    claimed = claims_done(text)

    # Assert
    assert claimed is True


def test_an_english_plain_fact_with_a_past_participle_is_not_a_claim():
    # Arrange
    text = "The project was created in May by its owner."

    # Act
    claimed = claims_done(text)

    # Assert
    assert claimed is False


# --- 2. The confirm card's question by verb --------------------------------

CONFIRM_PACKAGE = "confirm-demo"


def handle(call):
    return {"ok": True}


CONFIRM_PLUGIN = build_plugin(
    CONFIRM_PACKAGE,
    "Confirm Demo",
    "1",
    tuple(
        ApiOperation(
            CONFIRM_PACKAGE,
            resource,
            verb,
            f"{__name__}:handle",
            summary=summary,
            item=False,
            project_scoped=True,
        )
        for resource, verb, summary in (
            ("reports", "publish", "レポートを公開する"),
            ("figures", "purge", "図を消す"),
            ("materials", "set-grade", "資料の区分を変える"),
            ("surveys", "tally", "アンケートを集計する"),
        )
    ),
)


def _question_ja(verb: str) -> str:
    """The Japanese confirm question of the demo operation with ``verb``,
    with the verbs configured as dev configures them."""
    with override_settings(
        SCITEX_HUB_ASSISTANT_EXPOSING_VERBS=("publish", "set-grade", "tally"),
        SCITEX_HUB_ASSISTANT_CONFIRM_VERBS=("purge",),
    ):
        actions = plugin_actions(CONFIRM_PLUGIN, lambda op: True)
    (action,) = [a for a in actions if a.verb == verb]
    return confirm_texts(action, action.title, "ja")["question"]


def test_a_publish_card_says_the_result_becomes_visible_to_others(
    compiled_catalogs,
):
    # Arrange
    verb = "publish"

    # Act
    question = _question_ja(verb)

    # Assert
    assert question == (
        "「レポートを公開する」を実行すると、結果がほかの人にも見えるように"
        "なります。実行しますか？"
    )


def test_a_deleting_card_says_it_deletes_or_overwrites_data(compiled_catalogs):
    # Arrange
    verb = "purge"

    # Act
    question = _question_ja(verb)

    # Assert
    assert question == "「図を消す」はデータを削除または上書きします。実行しますか？"


@pytest.mark.guards(defect="a grade change's card said results become visible")
def test_a_grade_change_card_says_it_changes_the_materials_grade(compiled_catalogs):
    # Arrange
    verb = "set-grade"

    # Act
    question = _question_ja(verb)

    # Assert
    assert question == (
        "「資料の区分を変える」で資料の扱い区分（公開・社内・機密）を変えます。"
        "実行しますか？"
    )


def test_another_configured_verb_asks_only_whether_to_run_it(compiled_catalogs):
    # Arrange
    verb = "tally"

    # Act
    question = _question_ja(verb)

    # Assert
    assert question == "「アンケートを集計する」を実行します。よろしいですか？"


# EOF
