"""The docs send an AI client to the address that takes a user's API key."""

import pytest

PAGES = ("web-api", "mcp-tools-https", "api-mcp")
HOST = "dev-hub.example.org"


def _page(client, settings, slug):
    settings.ALLOWED_HOSTS = [HOST]
    response = client.get(
        f"/apps/docs/content/{slug}/", headers={"host": HOST}, follow=True
    )
    return response.content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize("slug", PAGES)
def test_the_configuration_names_this_deployments_address(client, settings, slug):
    # Arrange
    expected = f'"url": "http://{HOST}/api/v1/mcp/few"'
    # Act
    page = _page(client, settings, slug).replace("&quot;", '"')
    # Assert
    assert expected in page


@pytest.mark.django_db
@pytest.mark.parametrize("slug", PAGES)
def test_the_operators_address_is_not_offered(client, settings, slug):
    # Arrange
    operators = "scitex.ai/mcp"
    # Act
    page = _page(client, settings, slug)
    # Assert
    assert operators not in page


@pytest.mark.django_db
@pytest.mark.parametrize("slug", PAGES)
def test_no_page_asks_for_a_permission_users_cannot_get(client, settings, slug):
    # Arrange
    asked = "<code>mcp</code> scope"
    # Act
    page = _page(client, settings, slug)
    # Assert
    assert asked not in page
