"""The cap is a cap for the month, also when the month has two invoices.

A plan that renews (or ends) within a month closes two windows in it. Every use
here first passes the Hub's own admission, as a call does.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.infra.spend_app.services import spend_cap
from apps.infra.spend_app.services.api_admission import ApiAdmission

from .test_overage_billing import (
    RecordingStripe,
    _deliver,
    _invoice,
    _provider,
    _rows,
    _use,
)

pytestmark = pytest.mark.django_db

CAP = Decimal("5")


def _call(user, usd, key):
    """A call that is let in, and then costs ``usd`` beyond the credit."""
    ApiAdmission._require_under_spend_cap(user)
    _use(user, usd, key)


def _renew(user, number):
    _deliver(
        _provider(RecordingStripe()),
        f"evt_m{number}",
        "invoice.created",
        _invoice(user, f"in_m{number}"),
    )


def _billed(user) -> Decimal:
    return sum((row.billed_usd for row in _rows(user)), Decimal("0"))


def test_two_invoices_of_one_month_stay_under_the_cap(user, subscription):
    # Arrange
    spend_cap.set_monthly_cap(user, CAP)
    _call(user, "4", "m-1")
    _renew(user, 1)
    _call(user, "3", "m-2")
    # Act
    _renew(user, 2)
    # Assert
    assert _billed(user) <= CAP


def test_one_invoice_stays_under_the_cap(user, subscription):
    # Arrange
    spend_cap.set_monthly_cap(user, CAP)
    _call(user, "4", "m-1")
    _call(user, "3", "m-2")
    # Act
    _renew(user, 1)
    # Assert
    assert _billed(user) == CAP


def test_the_second_invoice_charges_what_the_cap_still_leaves(user, subscription):
    # Arrange
    spend_cap.set_monthly_cap(user, CAP)
    _call(user, "4", "m-1")
    _renew(user, 1)
    _call(user, "3", "m-2")
    # Act
    _renew(user, 2)
    # Assert
    assert [row.billed_usd for row in _rows(user)] == [Decimal("4"), Decimal("1")]


def test_after_the_cap_is_lowered_nothing_more_is_charged(user, subscription):
    # Arrange: a call was running when the cap went below what is already paid
    spend_cap.set_monthly_cap(user, CAP)
    _call(user, "4", "m-1")
    _renew(user, 1)
    spend_cap.set_monthly_cap(user, Decimal("3"))
    _use(user, "2", "m-2")
    # Act
    _renew(user, 2)
    # Assert
    assert _billed(user) == Decimal("4")
