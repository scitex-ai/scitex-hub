"""A test is a browser test by the fixture it uses, not by a parameter's name."""

from types import SimpleNamespace

import pytest

from tests.conftest import _BROWSER_FIXTURES, browser_fixtures_of


@pytest.mark.parametrize("page", ["/contact/"])
def test_a_parameter_called_page_does_not_count(request, page):
    # Arrange
    test = request.node
    # Act
    found = browser_fixtures_of(test)
    # Assert
    assert (page, found) == ("/contact/", set())


@pytest.mark.parametrize("name", sorted(_BROWSER_FIXTURES))
def test_a_fixture_of_a_plugin_counts(name):
    # Arrange
    def fixture():
        """Stands in this module, as a real one stands in a plugin's."""

    info = SimpleNamespace(name2fixturedefs={name: [SimpleNamespace(func=fixture)]})
    test = SimpleNamespace(nodeid="t", fixturenames=[name], _fixtureinfo=info)
    # Act
    found = browser_fixtures_of(test)
    # Assert
    assert found == {name}


def test_a_name_that_cannot_be_told_apart_stops_the_run():
    # Arrange
    info = SimpleNamespace(name2fixturedefs={})
    test = SimpleNamespace(nodeid="t", fixturenames=["page"], _fixtureinfo=info)
    # Act
    with pytest.raises(pytest.UsageError) as stopped:
        browser_fixtures_of(test)
    # Assert
    assert "'page'" in str(stopped.value)
