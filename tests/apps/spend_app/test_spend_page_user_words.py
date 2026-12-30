"""The spend page speaks the user's words, never internal meter ids.

Operator onboarding review (2026-12-05): Settings > Spend controls showed the
meter ids ``workload_sessions+platform_jobs``, ``filesystem_scan`` and
``unmeasured`` as "Source", with "provisional" badges. The JSON API and the
ledger keep the ids; the page shows short labels.
"""

import re

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db

INTERNAL_IDS = re.compile(r"workload_sessions|platform_jobs|filesystem_scan|unmeasured")


def _page(client, user, lang="en"):
    client.force_login(user)
    return client.get(reverse("spend_app:settings"), HTTP_ACCEPT_LANGUAGE=lang)


def _lines_table(html):
    return re.search(r"<table[^>]*data-spend-lines.*?</table>", html, flags=re.S).group(
        0
    )


def test_the_spend_page_names_no_internal_meter(client, user):
    # Arrange
    html = _page(client, user).content.decode()
    # Act
    leaks = INTERNAL_IDS.findall(html)
    # Assert
    assert leaks == []


def test_the_spend_page_labels_each_resource_in_plain_words(client, user):
    # Arrange
    html = _page(client, user).content.decode()
    # Act
    table = _lines_table(html)
    # Assert
    assert all(word in table for word in ("Compute", "Storage", "Data transfer"))


def test_the_spend_page_calls_unmetered_figures_an_estimate(client, user):
    # Arrange
    html = _page(client, user).content.decode()
    # Act
    table = _lines_table(html)
    # Assert
    assert "provisional" not in table and "estimate" in table


def test_the_status_api_keeps_the_meter_ids(client, user):
    # Arrange
    client.force_login(user)
    # Act
    payload = client.get(reverse("spend_app:status_api")).json()
    # Assert
    assert {line["source"] for line in payload["lines"]} >= {"filesystem_scan"}


def test_every_metered_resource_has_a_label():
    # Arrange
    from apps.infra.spend_app.views import display_lines

    class _Line:
        def __init__(self, resource):
            self.resource, self.unit, self.quantity = resource, "x", 0
            self.amount_usd, self.provisional = 0, True

    class _Status:
        class terms:
            included_storage_gb, storage_tier = 64, "Cool"

        class snapshot:
            lines = [_Line(r) for r in ("compute", "storage", "egress")]

    # Act
    sources = {row["source"] for row in display_lines(_Status)}
    # Assert
    assert "Usage records" not in sources
