"""A package's own skill tools are never offered as container tools.

``<group>_skills_list`` / ``<group>_skills_get`` duplicate the pane's
in-process ``skill_read`` (assistant/skill_reader.py), cost tool slots, and
each call starts the user's SciTeX Workspace. Real pieces: Django's real
cache and the pane's real tool selection.
"""

import pytest
from django.core.cache import cache

from apps.infra.llm_app.assistant import container_catalogue
from apps.infra.llm_app.assistant import container_operations as co
from tests.apps.llm_app.test_assistant_container_operations import (  # noqa: F401
    _context,
    pane,
)

pytestmark = pytest.mark.django_db

LISTED = [
    {"name": "figrecipe_plt_plot", "schema": {}},
    {"name": "figrecipe_skills_list", "schema": {}},
    {"name": "figrecipe_skills_get", "schema": {}},
    {"name": "stats_skills_get", "schema": {}},
]


@pytest.mark.parametrize(
    "name, offered",
    [
        ("figrecipe_skills_list", False),
        ("figrecipe_skills_get", False),
        ("stats_skills_get", False),
        ("figrecipe_plt_plot", True),
        ("figrecipe_skills", True),  # not one of the two reader tools
    ],
)
def test_a_skill_reader_tool_is_never_offered(name, offered):
    # Arrange
    expected = offered
    # Act
    kept = container_catalogue.is_offered(name)
    # Assert
    assert kept is expected


@pytest.mark.usefixtures("pane")
def test_the_stored_catalogue_drops_the_skill_tools():
    # Arrange
    version = co.image_version()
    # Act
    co.store_catalogue(version, LISTED)
    # Assert
    assert [t.name for t in co.catalogue(version)] == ["figrecipe_plt_plot"]


@pytest.mark.usefixtures("pane")
def test_a_catalogue_stored_before_the_filter_drops_them_too():
    # Arrange
    version = co.image_version()
    cache.set(container_catalogue._key(version), LISTED)
    # Act
    kept = [t.name for t in co.catalogue(version)]
    # Assert
    assert kept == ["figrecipe_plt_plot"]


@pytest.mark.usefixtures("pane")
def test_the_pane_offers_no_skill_tool():
    # Arrange
    cache.set(container_catalogue._key(co.image_version()), LISTED)
    # Act
    names = {a.name for a in co.container_actions(_context())}
    # Assert
    assert names == {"figrecipe_plt_plot"}


# EOF
