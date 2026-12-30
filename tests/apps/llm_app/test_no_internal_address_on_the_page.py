"""The browser learns a provider's public address, never one of our own network."""

import pytest

from apps.infra.llm_app.views.chat_destination import for_the_page


@pytest.mark.parametrize(
    "address, shown",
    [
        ("http://172.20.0.1:18780/v1", ""),
        ("http://127.0.0.1:9/v1", ""),
        ("http://gateway:8080/v1", ""),
        ("http://llm.internal/v1", ""),
        ("https://api.groq.com/openai/v1", "https://api.groq.com/openai/v1"),
        ("https://api.deepseek.com/v1", "https://api.deepseek.com/v1"),
    ],
)
def test_only_a_public_address_reaches_the_page(address, shown):
    # Arrange
    row = {"id": "a", "provider": "P", "model": "m", "api_base": address}
    # Act
    sent = for_the_page(row)
    # Assert
    assert sent == {**row, "api_base": shown}
