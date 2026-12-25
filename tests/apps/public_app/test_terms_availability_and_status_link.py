"""Terms carry the availability / change clauses and link the public status
page; the site footer links it too (operator 2026-12-04, uid 426)."""

from __future__ import annotations

import pytest
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_terms_state_the_as_is_availability_clause_and_link_the_status_page():
    # Arrange
    status_href = reverse("public_app:public-status")
    # Act
    html = Client().get("/terms/").content.decode()
    # Assert
    assert (
        "provided as is" in html,
        "24 hours a day, 7 days a week" in html,
        "in advance where reasonably possible" in html,
        f'href="{status_href}"' in html,
        "data-pending-operator-review" not in html,
    ) == (True, True, True, True, True)


def test_the_footer_links_the_status_page():
    # Arrange: /server-status/ renders the public service list for visitors.
    status_href = reverse("public_app:server_status")
    # Act
    html = Client().get("/pricing/", follow=True).content.decode()
    # Assert
    assert f'href="{status_href}"' in html
