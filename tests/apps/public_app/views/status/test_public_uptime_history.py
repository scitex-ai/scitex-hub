"""The public 90-day uptime bars show RECORDED history only.

The Web Application row comes from the per-minute site probe
(SiteHealthProbe); services without a history show "unknown" days and no
percentage, never invented operational days. Probes are kept 90 days.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def _probes(day_offset: int, healthy: int, failed: int = 0):
    from apps.infra.public_app.models import SiteHealthProbe

    when = NOW - timedelta(days=day_offset)
    rows = [
        SiteHealthProbe(timestamp=when, is_healthy=True, response_time_ms=50.0)
        for _ in range(healthy)
    ] + [
        SiteHealthProbe(timestamp=when, is_healthy=False, response_time_ms=None)
        for _ in range(failed)
    ]
    SiteHealthProbe.objects.bulk_create(rows)


def test_days_without_probes_are_unknown_not_operational():
    # Arrange
    from apps.infra.public_app.views.status.public_status import site_uptime_history

    # Act
    states, pct = site_uptime_history(now=NOW)
    # Assert
    assert (len(states), set(states), pct) == (90, {"unknown"}, None)


def test_recorded_days_are_classified_from_the_probe_ratio():
    # Arrange
    from apps.infra.public_app.views.status.public_status import site_uptime_history

    _probes(2, healthy=100)  # operational
    _probes(1, healthy=96, failed=4)  # degraded
    _probes(0, healthy=50, failed=50)  # down
    # Act
    states, pct = site_uptime_history(now=NOW)
    # Assert
    assert (states[-3:], states[0], pct) == (
        ["operational", "degraded", "down"],
        "unknown",
        f"{246 / 300 * 100:.2f}",
    )


def test_only_the_web_application_row_carries_history():
    # Arrange
    from apps.infra.public_app.views.status import public_status

    _probes(5, healthy=10)
    data = {
        "database": {"is_running": True},
        "redis": {"is_running": True},
        "ssh_services": [],
        "api_services": [],
    }
    # Act
    services = {s["name"]: s for s in public_status._collect_services(data)}
    web, db = services["Web Application"], services["Database"]
    # Assert
    assert (
        web["uptime_pct"],
        "operational" in web["uptime_days"][:-1],
        db["uptime_pct"],
        set(db["uptime_days"][:-1]),
    ) == ("100.00", True, None, {"unknown"})


@pytest.mark.parametrize(
    "language,said",
    [
        ("en", "Reachable 80.00% of the time (days measured: 2)"),
        ("ja", "利用できた時間 80.00%（測定した日数：2 日）"),
    ],
)
def test_the_page_says_how_many_days_were_measured(language, said):
    # Arrange
    from django.template.loader import render_to_string
    from django.utils import translation

    from apps.infra.public_app.views.status import public_status

    now = datetime.now(timezone.utc)
    offset = (now - NOW).days
    _probes(-offset + 3, healthy=8)
    _probes(-offset + 5, healthy=0, failed=2)
    data = {
        "database": {"is_running": True},
        "redis": {"is_running": True},
        "ssh_services": [],
        "api_services": [],
    }
    status = {
        "overall": "operational",
        "services": public_status._collect_services(data),
    }
    # Act
    with translation.override(language):
        html = render_to_string(
            "public_app/server_status_partials/public_services.html",
            {"status": status},
        )
    # Assert
    assert said in html


def test_probe_rows_are_kept_ninety_days():
    # Arrange
    from apps.infra.public_app.models import SiteHealthProbe
    from apps.infra.public_app.tasks.metrics import collect_server_metrics

    now = datetime.now(timezone.utc)
    SiteHealthProbe.objects.create(timestamp=now - timedelta(days=60), is_healthy=True)
    SiteHealthProbe.objects.create(timestamp=now - timedelta(days=95), is_healthy=True)
    # Act
    collect_server_metrics()
    # Assert
    assert SiteHealthProbe.objects.count() == 1
