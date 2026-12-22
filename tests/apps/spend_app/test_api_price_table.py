#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The per-API price table: cost from measurements, proposal rule, and the fee floor.

``test_every_configured_fee_covers_its_measured_cost`` is the guard the
operator asked for: it reads the REAL configured fees (``settings.CREDITS``)
and the committed baseline of measured workloads, and fails if any fee is
below p95 cost x 1.0 or if a priced operation was never measured.
Real PostgreSQL ledger for the ledger path; no mocks (STX-NM001).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.infra.spend_app.credits import price_table


def test_the_bill_of_an_outside_service_is_part_of_the_cost():
    # Arrange
    sample = {"cpu_seconds": 0, "egress_bytes": 0, "external_usd": 0.005}
    # Act
    cost = price_table.cost_of(sample)
    # Assert
    assert cost == Decimal("0.005")


def test_every_configured_fee_covers_its_measured_cost():
    # Arrange: the deployed CREDITS and the committed baseline, unmodified
    baseline = price_table.sample_costs(price_table.load_samples())
    # Act
    rows = price_table.build_table(ledger={}, baseline=baseline)
    # Assert
    assert price_table.fees_below_cost(rows) == []


@pytest.mark.parametrize(
    ("operation", "fee", "expected"),
    [
        ("writer.compiles.create", "0.10", ""),
        ("writer.compiles.create", "0.000000001", "below"),
        ("never.measured", "0.10", "never measured"),
    ],
    ids=["covered", "below-cost", "unmeasured"],
)
def test_the_fee_floor_flags_a_fee_below_cost_or_never_measured(
    operation, fee, expected
):
    # Arrange
    baseline = price_table.sample_costs(price_table.load_samples())
    # Act
    problems = price_table.fees_below_cost(
        price_table.build_table(
            ledger={}, baseline=baseline, current_fees={operation: Decimal(fee)}
        )
    )
    # Assert
    assert (bool(problems), expected in " | ".join(problems)) == (bool(expected), True)


@pytest.mark.parametrize(
    ("p95", "expected"),
    [
        (Decimal("0.0000001"), Decimal("0.01")),  # below the minimum
        (Decimal("0.05"), Decimal("0.06")),  # 0.05 x 1.2 = 0.06
        (Decimal("0.051"), Decimal("0.07")),  # 0.0612 rounds UP to 0.07
    ],
)
def test_the_proposal_is_max_of_minimum_and_marked_up_cost_rounded_up(p95, expected):
    # Arrange
    rule = {
        "minimum": Decimal("0.01"),
        "margin": Decimal("1.2"),
        "step": Decimal("0.01"),
    }
    # Act
    proposed = price_table.propose(p95, **rule)
    # Assert
    assert proposed == expected


def test_compute_cost_follows_the_catalog_rate_card():
    # Arrange: 3600 CPU-seconds = one CPU-Unit-hour at the catalog's 0.05 USD
    measurement = {"cpu_seconds": 3_600, "egress_bytes": 0}
    # Act
    cost = price_table.cost_of(measurement)
    # Assert
    assert cost == Decimal("0.05")


def test_the_p95_is_an_observed_value():
    # Arrange
    values = [Decimal(v) for v in ("1", "2", "3", "4", "100")]
    # Act
    p95 = price_table.quantile(values, 0.95)
    # Assert
    assert p95 == Decimal("100")


@pytest.mark.django_db
def test_the_ledger_sums_a_request_and_its_job_event_and_excludes_fees(
    settings, django_user_model
):
    # Arrange: a compile call (fee 0.10, no compute) and its job (72 CPU-seconds)
    from apps.infra.auth_app.models import EmailVerification
    from apps.infra.spend_app.credits import grants, meter

    settings.CREDITS = {
        "free_monthly_grant_usd": "1.00",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {"writer.compiles.create": "0.10"},
        "purchases_enabled": False,
        "packs": [],
    }
    user = django_user_model.objects.create_user(
        username="price-ledger", password="x", email="p@example.com"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    grants.ensure_monthly_grant(user)
    base = {
        "request_id": "req-price",
        "operation_id": "writer.compiles.create",
        "user_id": user.pk,
        "payer": "caller",
        "status": 202,
        "egress_bytes": 0,
    }
    meter.record_event({**base, "cpu_seconds": 0})
    meter.record_event({**base, "job_id": "job-1", "cpu_seconds": 72})
    # Act
    costs = price_table.ledger_costs(days=1)
    # Assert: 72 s at 0.05 USD/h = 0.001 USD; the 0.10 fee is not a cost
    assert costs == {"writer.compiles.create": [Decimal("0.001")]}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
