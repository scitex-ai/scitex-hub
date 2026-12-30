"""A project's reset finds its conversations by the scope kept with each message."""

import json

import pytest

from apps.infra.project_app.services.project_reset import _scoped_to


@pytest.mark.parametrize(
    "scope, named",
    [
        (["ai", "ann/demo"], True),
        (["ai", "ann/demo", "confidential"], True),
        (["ai", "ann/other", "confidential"], False),
        (["ann/demo"], False),
        ("ann/demo", False),
    ],
)
def test_a_message_belongs_to_the_project_its_scope_names(scope, named):
    # Arrange
    text = json.dumps(scope)
    # Act
    found = _scoped_to(text, {"demo", "ann/demo"})
    # Assert
    assert found is named
