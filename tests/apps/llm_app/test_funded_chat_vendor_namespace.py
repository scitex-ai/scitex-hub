"""Funded chat: a provider that hosts other vendors' models can be configured.

Some providers list models under the vendor's namespace ("openai/gpt-oss-20b"
served by a third party). The operator names such a model in full, provider
first: "<provider>/<vendor>/<model>". A model without the provider prefix is
still refused.
"""

import pytest
from django.test import override_settings

from apps.infra.llm_app.funded_chat.config import (
    FundedChatConfigurationError,
    load_funded_chat_config,
)

SAFE = {
    "SCITEX_FUNDED_CHAT_ENABLED": True,
    "SCITEX_FUNDED_CHAT_PROVIDER": "groq",
    "SCITEX_FUNDED_CHAT_MODEL": "groq/openai/gpt-oss-20b",
    "SCITEX_FUNDED_CHAT_API_KEY": "not-read-by-test",
    "SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD": "5",
    "SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD": "3",
    "SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD": "0.05",
}


def test_vendor_namespaced_model_of_the_provider_is_sent_unchanged():
    # Arrange
    settings = dict(SAFE)
    # Act
    with override_settings(**settings):
        config = load_funded_chat_config()
    # Assert
    assert config.litellm_model == "groq/openai/gpt-oss-20b"


def test_vendor_namespaced_model_is_accounted_under_the_configured_provider():
    # Arrange
    settings = dict(SAFE)
    # Act
    with override_settings(**settings):
        config = load_funded_chat_config()
    # Assert
    assert config.provider == "groq"


@pytest.mark.parametrize(
    "model",
    [
        "openai/gpt-oss-20b",
        "groq/openai/gpt-oss-20b/extra",
        "groq/openai/",
        "groq//gpt-oss-20b",
        "groq/",
    ],
)
def test_model_outside_the_provider_prefix_or_malformed_is_refused(model):
    # Arrange
    settings = dict(SAFE, SCITEX_FUNDED_CHAT_MODEL=model)
    # Act
    with override_settings(**settings):
        # Assert
        with pytest.raises(FundedChatConfigurationError):
            load_funded_chat_config()


def _echoed_response(model: str):
    """A provider response as LiteLLM returns it: the model name the provider echoes."""
    from litellm import ModelResponse, Usage

    return ModelResponse(
        model=model,
        choices=[
            {
                "message": {"role": "assistant", "content": "hi"},
                "finish_reason": "stop",
            }
        ],
        usage=Usage(prompt_tokens=2000, completion_tokens=300, total_tokens=2300),
    )


def test_response_echoing_the_vendor_model_name_is_priced_as_the_provider():
    # Arrange
    from apps.infra.llm_app.funded_chat.provider import response_cost

    with override_settings(**SAFE):
        config = load_funded_chat_config()
    response = _echoed_response("openai/gpt-oss-20b")
    # Act
    cost = response_cost(config, response)
    # Assert
    assert cost > 0


def test_response_of_a_plain_provider_model_keeps_its_price():
    # Arrange
    from apps.infra.llm_app.funded_chat.provider import response_cost

    settings = dict(
        SAFE,
        SCITEX_FUNDED_CHAT_PROVIDER="deepseek",
        SCITEX_FUNDED_CHAT_MODEL="deepseek-chat",
    )
    with override_settings(**settings):
        config = load_funded_chat_config()
    response = _echoed_response("deepseek-chat")
    # Act
    cost = response_cost(config, response)
    # Assert
    assert cost > 0
