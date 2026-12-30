"""What a provider read from its prompt cache is kept, where it says so."""

import uuid

import pytest

from apps.infra.llm_app.assistant.cached_tokens import cached_tokens
from apps.infra.llm_app.assistant.usage import assistant_usage
from apps.infra.llm_app.models import AssistantStep


@pytest.mark.parametrize(
    "usage, count",
    [
        ({"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": 7}}, 7),
        ({"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": 0}}, 0),
        ({"input_tokens": 2, "cache_read_input_tokens": 7}, 7),
        ({"prompt_tokens": 9, "prompt_cache_hit_tokens": 7}, 7),
        ({"prompt_tokens": 9, "prompt_tokens_details": None}, None),
        ({"prompt_tokens": 9}, None),
        ({"prompt_tokens_details": {"cached_tokens": "7"}}, None),
        (None, None),
    ],
)
def test_the_cached_tokens_of_each_provider(usage, count):
    # Arrange
    given = usage
    # Act
    found = cached_tokens(given)
    # Assert
    assert found == count


def _round(user, asked, cached):
    AssistantStep.objects.create(
        user=user,
        project_ref="reader/lab",
        turn_id=uuid.uuid4(),
        kind="model",
        name="m",
        status="ok",
        input_tokens=asked,
        output_tokens=1,
        cached_tokens=cached,
    )


@pytest.mark.django_db
def test_the_month_says_what_was_cached_and_out_of_what(django_user_model):
    # Arrange: a provider that says it, and one that does not
    user = django_user_model.objects.create_user("reader")
    _round(user, 100, 80)
    _round(user, 50, 0)
    _round(user, 1000, None)
    # Act
    model = assistant_usage(user, "reader/lab")["model"]
    # Assert
    assert (
        model["input_tokens"],
        model["cached_tokens"],
        model["cache_known_for_tokens"],
    ) == (1150, 80, 150)
