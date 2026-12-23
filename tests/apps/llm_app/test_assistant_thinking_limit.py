"""An entry's ``thinking_tokens`` goes to its server, and to no other."""

import json

import pytest

from apps.infra.llm_app.assistant import transport
from apps.infra.llm_app.assistant.destinations import _entry

ENTRY = {
    "label": "Ours",
    "provider": "Ours",
    "model": "qwen",
    "api_base": "http://127.0.0.1:9/v1",
    "api_key_env": "NO_SUCH_KEY_IN_THE_TESTS",
}


@pytest.mark.parametrize(
    "more, sent",
    [
        ({"thinking_tokens": 4096}, 4096),
        ({}, None),
        ({"thinking_tokens": 0}, None),
    ],
)
def test_the_limit_is_sent_only_when_the_entry_names_one(monkeypatch, more, sent):
    # Arrange
    monkeypatch.setenv("NO_SUCH_KEY_IN_THE_TESTS", "x")
    entry = _entry({**ENTRY, **more})
    # Act
    request = transport._request(entry, {"messages": []}, accept="application/json")
    # Assert
    assert json.loads(request.data).get("thinking_token_budget") == sent


def test_a_limit_that_is_no_number_is_refused(monkeypatch):
    # Arrange
    monkeypatch.setenv("NO_SUCH_KEY_IN_THE_TESTS", "x")
    # Act
    with pytest.raises(ValueError) as refusal:
        _entry({**ENTRY, "thinking_tokens": "many"})
    # Assert
    assert "thinking_tokens" in str(refusal.value)
