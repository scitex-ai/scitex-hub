"""The migrations of the assistant's tables describe the models as they are."""

from io import StringIO

import pytest
from django.core.management import call_command


@pytest.mark.django_db
def test_no_model_change_is_without_a_migration():
    # Arrange
    out = StringIO()
    # Act
    call_command("makemigrations", "llm_app", dry_run=True, stdout=out)
    # Assert
    assert "No changes detected" in out.getvalue()
