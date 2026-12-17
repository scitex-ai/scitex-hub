"""A short serving-window gap keeps the same model; a long outage falls back.

Operator, 2026-12-17: during TSUBAME's few-second window switches the pane
waits on the same model and says 「切り替え中です。少しお待ちください…」; only
an outage longer than the entry's ``fallback_after_seconds`` goes to Groq.
Real localhost stand-ins answer as the providers.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from tests.apps.llm_app.test_assistant_fallback import (  # noqa: F401  (fixture)
    _Endpoint,
    _own,
    default_on,  # noqa: F811  (pytest fixture imported above)
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream

FAST_RETRY = {
    "SCITEX_HUB_MANAGED_ASSISTANT_ENABLED": True,
    "SCITEX_HUB_ASSISTANT_DEFAULT_LABEL": "GPT-OSS 120B · Groq",
    "SCITEX_HUB_ASSISTANT_HEALTH_CACHE_SECONDS": 0,
    "SCITEX_HUB_ASSISTANT_RETRY_INITIAL_SECONDS": 0.05,
    "SCITEX_HUB_ASSISTANT_RETRY_MAX_SECONDS": 0.1,
}


def _turn(client, prompt="こんにちは"):
    chosen = client.get(reverse("llm_app:api_current_model")).json()["destinations"][0]
    events = _stream(
        client.post(
            reverse("llm_app:api_chat_stream"),
            {"prompt": prompt, "destination_id": chosen["id"]},
            content_type="application/json",
        )
    )
    return (
        [e.get("text") for e in events if e["type"] == "waiting"],
        "".join(e["text"] for e in events if e["type"] == "chunk"),
        [e for e in events if e["type"] == "error"],
    )


def _entry(base, seconds):
    entry = _own(base)
    entry[0]["fallback_after_seconds"] = seconds
    return json.dumps(entry)


@pytest.mark.django_db(transaction=True)
@override_settings(**FAST_RETRY)
def test_a_short_gap_is_waited_out_on_the_same_model(default_on, compiled_catalogs):  # noqa: F811  (pytest fixture imported above)
    # Arrange: the next two probes fail (the window is switching), then it answers.
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        default_on(groq.base)
        own.down_probes = 2
        with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=_entry(own.base, 120)):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))
            client.cookies["django_language"] = "ja"

            # Act
            waiting, text, errors = _turn(client)

    # Assert
    assert (waiting, text, errors, own.chats, groq.chats) == (
        ["切り替え中です。少しお待ちください…"],
        "from own",
        [],
        1,
        0,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(**FAST_RETRY)
def test_an_outage_longer_than_the_window_falls_back_and_later_turns_do_not_wait(
    default_on,  # noqa: F811  (pytest fixture imported above)
):
    # Arrange: the endpoint stays down; the window is one second.
    with _Endpoint("from groq") as groq, _Endpoint("from own", 503) as own:
        default_on(groq.base)
        with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=_entry(own.base, 1)):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))

            # Act
            first = _turn(client, "first")
            second = _turn(client, "second")

    # Assert
    note = "*Our own AI is resting, so GPT-OSS 120B · Groq answered.*\n\n"
    assert (
        first[0],
        first[1],
        second[0],
        second[1],
        own.chats,
        groq.chats,
    ) == (
        ["Switching over. Please wait a moment…"],
        note + "from groq",
        [],
        note + "from groq",
        0,
        2,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(**FAST_RETRY)
def test_without_a_window_the_fallback_is_immediate(default_on):  # noqa: F811  (pytest fixture imported above)
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own", 503) as own:
        default_on(groq.base)
        with override_settings(
            SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(_own(own.base))
        ):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))

            # Act
            waiting, text, _errors = _turn(client, "now")

    # Assert
    assert (waiting, text.endswith("from groq"), own.chats) == ([], True, 0)


def _no_fallback(base, seconds):
    entry = _own(base, fallback="")
    entry[0]["fallback_after_seconds"] = seconds
    return json.dumps(entry)


@pytest.mark.django_db(transaction=True)
@override_settings(**FAST_RETRY)
def test_without_a_fallback_a_long_outage_says_paused_and_sends_nothing_out(
    default_on,  # noqa: F811  (pytest fixture imported above)
    compiled_catalogs,
):
    # Arrange: operator 2026-12-17, nothing goes to an external service.
    with _Endpoint("from groq") as groq, _Endpoint("from own", 503) as own:
        default_on(groq.base)
        with override_settings(
            SCITEX_HUB_ASSISTANT_DESTINATIONS=_no_fallback(own.base, 1)
        ):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))
            client.cookies["django_language"] = "ja"

            # Act
            first = _turn(client, "first")
            second = _turn(client, "second")

    # Assert
    paused = "自前の AI（OWN）が休止中です。少し待ってからもう一度お試しください。"
    assert (first, second, own.chats, groq.chats) == (
        (["切り替え中です。少しお待ちください…"], paused, []),
        ([], paused, []),
        0,
        0,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(**FAST_RETRY)
def test_without_a_fallback_a_short_gap_still_keeps_the_same_model(default_on):  # noqa: F811
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        default_on(groq.base)
        own.down_probes = 2
        with override_settings(
            SCITEX_HUB_ASSISTANT_DESTINATIONS=_no_fallback(own.base, 120)
        ):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))

            # Act
            waiting, text, errors = _turn(client)

    # Assert
    assert (len(waiting), text, errors, own.chats, groq.chats) == (
        1,
        "from own",
        [],
        1,
        0,
    )
