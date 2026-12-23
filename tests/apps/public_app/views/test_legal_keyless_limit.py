"""Article 5 (4) of the terms says the limit for calls without a key."""

import re

import pytest

SAID = {
    "ja": "IP アドレスごとに、1時間あたり 60 回までに制限されます。",
    "en": "are limited per IP address to 60 per hour. Calls made with an API key",
}


@pytest.mark.django_db
@pytest.mark.parametrize("language", sorted(SAID))
def test_the_terms_say_the_hourly_limit(client, settings, language):
    # Arrange
    settings.LEGAL_PAGES_V2_ENABLED = True
    address = f"/terms/?lang={language}"
    # Act
    page = client.get(address).content.decode()
    # Assert
    assert SAID[language] in re.sub(r"\s+", " ", re.sub("<[^>]+>", "", page))
