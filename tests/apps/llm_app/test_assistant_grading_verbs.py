"""Changing a material's grade always asks the user, whatever is configured."""

import pytest
from django.test import override_settings

from apps.infra.llm_app.assistant.app_operations import exposing_verbs


@pytest.mark.parametrize("configured", [(), ("publish",)])
def test_a_change_of_grade_is_always_confirmed(configured):
    # Arrange
    setting = override_settings(SCITEX_HUB_ASSISTANT_EXPOSING_VERBS=configured)
    # Act
    with setting:
        verbs = exposing_verbs()
    # Assert
    assert {"set-grade", "grade", "publish"} <= verbs
