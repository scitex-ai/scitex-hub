"""The monthly plans' included compute credit is live (beta decision 2026-12-15).

It offsets metered usage before any cap or invoice: a month whose usage stays
inside the included credit costs nothing beyond the plan fee.
"""

from decimal import Decimal

import pytest

pytestmark = pytest.mark.django_db


def test_paid_plan_terms_count_the_included_credit():
    # Arrange
    from apps.infra.public_app.pricing import load_pricing
    from apps.infra.spend_app.services import catalog

    row = next(
        r for r in load_pricing()["published_prices"] if r["id"] == "subscription-student"
    )
    # Act
    terms = catalog.plan_terms("subscription-student")
    # Assert
    assert terms.included_compute_credit_usd == Decimal(
        str(row["attributes"]["included_compute_credit"]["amount"])
    )


def test_included_credit_offsets_usage_before_the_cap(user, workload, subscription):
    # Arrange
    from apps.infra.spend_app.services import gate

    workload(cpus=2, hours=1.0)  # cents of usage, well inside the credit
    # Act
    status = gate.account_status(user, fresh=True)
    # Assert
    assert status.spend_usd == Decimal("0")
