"""The filter field of the documentation, in the reader's language."""

from __future__ import annotations

import pytest


@pytest.mark.django_db
@pytest.mark.parametrize(
    "language, words",
    [("ja", "キーワードで絞り込む"), ("en", "Filter documents with keywords")],
)
def test_the_filter_field_speaks_the_language_of_the_reader(client, language, words):
    # Arrange
    client.cookies["django_language"] = language
    # Act
    html = client.get("/apps/docs/", HTTP_X_WORKSPACE_SHELL="1").content.decode()
    # Assert
    assert f'data-words="{words}"' in html


# EOF
