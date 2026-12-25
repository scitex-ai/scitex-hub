"""/api/v1/hub/changes over real HTTP: the public API change log (API-C002)."""

from __future__ import annotations

from django.test import Client, TestCase, override_settings

API = "/api/v1/hub/changes"
EVENTS_ID = "api_v1_hub_events__api_events"


def _rows(**params):
    params.setdefault("limit", 200)
    return Client().get(API, params).json()["data"]


def _events_row(rows):
    return next(row for row in rows if row["id"] == EVENTS_ID)


@override_settings(SCITEX_API_BETA_LAUNCH_DATE=None)
class HubChangesTest(TestCase):
    def test_an_anonymous_caller_reads_the_change_log(self):
        # Arrange
        client = Client()
        # Act
        response = client.get(API)
        # Assert
        assert (response.status_code, response.json()["data"] != []) == (200, True)

    def test_a_row_names_the_legacy_route_and_its_successor(self):
        # Arrange
        rows = _rows()
        # Act
        row = _events_row(rows)
        # Assert
        assert row == {
            "id": EVENTS_ID,
            "kind": "deprecation",
            "legacy_pattern": "^/api/events/",
            "successor": "/api/v1/hub/events",
            "deprecated_date": "2026-11-28",
            "sunset_date": None,
        }

    def test_change_ids_are_unique_per_row(self):
        # Arrange
        rows = _rows()
        # Act
        ids = [row["id"] for row in rows]
        # Assert
        assert len(ids) == len(set(ids))

    def test_no_sunset_date_without_a_beta_launch_date(self):
        # Arrange
        rows = _rows()
        # Act
        sunsets = {row["sunset_date"] for row in rows}
        # Assert
        assert sunsets == {None}

    @override_settings(SCITEX_API_BETA_LAUNCH_DATE="2027-01-15")
    def test_the_sunset_date_follows_the_beta_launch_date(self):
        # Arrange
        rows = _rows()
        # Act
        sunset = _events_row(rows)["sunset_date"]
        # Assert
        assert sunset == "2027-07-15"

    @override_settings(SCITEX_API_BETA_LAUNCH_DATE="2027-01-15")
    def test_a_twelve_month_entry_sunsets_a_year_after_beta(self):
        # Arrange
        row = next(
            r
            for r in _rows()
            if r["legacy_pattern"] == r"^/api/v1/scholar/(search|info)/$"
        )
        # Act
        sunset = row["sunset_date"]
        # Assert
        assert sunset == "2028-01-15"

    def test_the_log_is_paginated(self):
        # Arrange
        total = len(_rows())
        # Act
        body = Client().get(API, {"limit": 1}).json()
        # Assert
        assert (len(body["data"]), body["has_more"]) == (1, total > 1)
