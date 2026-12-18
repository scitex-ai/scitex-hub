"""Prepaid-credit ledger tables (imported by ``spend_app.models``).

Operator direction 2026-11-29: a Free plan plus prepaid credits, with no
subscriptions. Two tables:

* :class:`CreditAccount` is one per payer: a user, or the SciTeX promotion
  account that pays for sponsored public use. It holds the CURRENT balance in
  two buckets, ``grant`` (the monthly free grant, which expires at month end)
  and ``paid`` (purchased packs, which never expire). Both have database CHECK
  constraints that stop them going below zero, and the row is locked for every
  change, so concurrent debits serialise and cannot overdraw.
* :class:`CreditEntry` is append-only, one row per movement. Every row records
  the balance after it and a hash chain (``row_hash = sha256(prev_hash ||
  canonical(row))``) per account, so a deleted or edited row is detectable.
  ``idempotency_key`` is unique: a replayed meter event, webhook or monthly
  grant run is a no-op.

The balance is a cache of the entries: :func:`credits.ledger.verify_account`
recomputes it from the entries and re-checks the chain.
"""

from __future__ import annotations

from decimal import Decimal

from django.contrib.auth.models import User
from django.db import models
from django.utils.translation import gettext_lazy as _

#: Six decimal places: one CPU-second at the catalog rate is about $0.000014.
AMOUNT = {"max_digits": 18, "decimal_places": 6}


class CreditAccount(models.Model):
    class Kind(models.TextChoices):
        USER = "user", "User"
        PROMOTION = "promotion", "SciTeX promotion budget"

    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.USER)
    user = models.OneToOneField(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="credit_account",
    )
    grant_balance_usd = models.DecimalField(default=Decimal("0"), **AMOUNT)
    paid_balance_usd = models.DecimalField(default=Decimal("0"), **AMOUNT)
    #: ``row_hash`` of this account's newest entry ("" before the first one).
    head_hash = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Credit account"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(grant_balance_usd__gte=0),
                name="credit_account_grant_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(paid_balance_usd__gte=0),
                name="credit_account_paid_non_negative",
            ),
            models.UniqueConstraint(
                fields=["kind"],
                condition=models.Q(kind="promotion"),
                name="credit_account_one_promotion_account",
            ),
        ]

    @property
    def balance_usd(self) -> Decimal:
        return self.grant_balance_usd + self.paid_balance_usd

    def __str__(self):
        who = self.user.username if self.user_id else self.kind
        return f"{who}: ${self.balance_usd}"


class PromotionAlert(models.Model):
    """One row per (month, usage kind, threshold): the promotion budget alert fired once."""

    THRESHOLDS = (50, 80, 100)

    period = models.CharField(max_length=7)
    usage_kind = models.CharField(max_length=64)
    threshold = models.PositiveSmallIntegerField()
    spend_usd = models.DecimalField(**AMOUNT)
    budget_usd = models.DecimalField(**AMOUNT)
    mode = models.CharField(max_length=16)
    created_at = models.DateTimeField(auto_now_add=True)
    emailed_at = models.DateTimeField(null=True, blank=True)
    email_error = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["period", "usage_kind", "threshold"],
                name="promotion_alert_once_per_period",
            )
        ]

    def __str__(self):
        return f"promotion {self.usage_kind} {self.period} {self.threshold}%"


class OverageCharge(models.Model):
    """One billing period's metered overage, as charged to the plan holder's card.

    A monthly plan (Academic / General) keeps running past its included
    credit, up to the holder's monthly cap; the usage the balance could not
    cover is the overage (``ledger.overage_usd``). At each period end it is
    added to the renewal invoice as one line (``credits.overage_billing``).

    ``period_key`` is the idempotency key: ``invoice:<renewal invoice>`` for a
    period closed by a renewal, ``final:<subscription>`` for the last period of
    a plan that ended. Windows are contiguous per account (each starts where
    the previous one ended), so no usage is billed twice or skipped.
    """

    class Status(models.TextChoices):
        PENDING = "pending", _("Being added to the invoice")
        NOTHING = "nothing", _("No usage beyond the included credit")
        INVOICED = "invoiced", _("On the invoice")
        PAID = "paid", _("Paid")
        FAILED = "failed", _("Payment failed")
        HELD = "held", _("Not charged (live payments are off)")

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="overage_charges"
    )
    period_key = models.CharField(max_length=255, unique=True)
    subscription_id = models.CharField(max_length=255)
    customer_id = models.CharField(max_length=255, blank=True, default="")
    pricing_id = models.CharField(max_length=64, blank=True, default="")
    window_start = models.DateTimeField()
    window_end = models.DateTimeField()
    #: Usage the balance could not cover in the window (before the cap).
    metered_usd = models.DecimalField(**AMOUNT)
    #: The holder's monthly cap when the period was closed.
    cap_usd = models.DecimalField(**AMOUNT)
    #: What is charged: ``min(metered, cap)``, never more than the cap.
    billed_usd = models.DecimalField(**AMOUNT)
    amount_cents = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    #: The invoice the overage line is on, and the line itself.
    invoice_id = models.CharField(max_length=255, blank=True, default="")
    invoice_item_id = models.CharField(max_length=255, blank=True, default="")
    hosted_invoice_url = models.URLField(max_length=1000, blank=True, default="")
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-window_end", "-pk"]
        verbose_name = "Overage charge"
        indexes = [models.Index(fields=["user", "-window_end"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(billed_usd__lte=models.F("cap_usd")),
                name="overage_charge_never_above_cap",
            ),
            models.CheckConstraint(
                condition=models.Q(billed_usd__lte=models.F("metered_usd")),
                name="overage_charge_never_above_usage",
            ),
        ]

    def __str__(self):
        return f"{self.user.username} overage ${self.billed_usd} ({self.period_key})"


class CreditEntry(models.Model):
    """Append-only. Application code never updates or deletes a row."""

    class Kind(models.TextChoices):
        GRANT = "grant", _("Monthly free grant")
        EXPIRY = "expiry", _("Unused grant expired")
        PURCHASE = "purchase", _("Credit pack purchase")
        DEBIT = "debit", _("Metered usage")
        PROMOTION = "promotion", _("Usage paid by the promotion budget")
        ADJUSTMENT = "adjustment", _("Operator adjustment")

    class Bucket(models.TextChoices):
        GRANT = "grant", "Grant"
        PAID = "paid", "Paid"
        NONE = "none", "None (recorded only)"

    account = models.ForeignKey(
        CreditAccount, on_delete=models.PROTECT, related_name="entries"
    )
    kind = models.CharField(max_length=16, choices=Kind.choices)
    #: Signed: grants and purchases are positive, debits negative. Split by bucket.
    grant_delta_usd = models.DecimalField(default=Decimal("0"), **AMOUNT)
    paid_delta_usd = models.DecimalField(default=Decimal("0"), **AMOUNT)
    #: What the usage would have cost; for a debit capped at the balance, the
    #: difference is the shortfall. For promotion rows, the sponsored amount.
    rated_usd = models.DecimalField(default=Decimal("0"), **AMOUNT)
    grant_balance_after_usd = models.DecimalField(**AMOUNT)
    paid_balance_after_usd = models.DecimalField(**AMOUNT)
    idempotency_key = models.CharField(max_length=200, unique=True)
    #: Billing month ``YYYY-MM`` (UTC) the entry belongs to.
    period = models.CharField(max_length=7)
    #: API key prefix that made the call (per-key usage), blank otherwise.
    token_id = models.CharField(max_length=32, blank=True, default="")
    operation_id = models.CharField(max_length=200, blank=True, default="")
    usage_kind = models.CharField(max_length=64, blank=True, default="")
    request_id = models.CharField(max_length=200, blank=True, default="")
    detail = models.JSONField(default=dict, blank=True)
    prev_hash = models.CharField(max_length=64, blank=True, default="")
    row_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = "Credit entry"
        verbose_name_plural = "Credit entries"
        indexes = [
            models.Index(fields=["account", "-created_at"]),
            models.Index(fields=["account", "period", "kind"]),
            models.Index(fields=["account", "token_id", "period"]),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("CreditEntry is append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("CreditEntry is append-only")

    @property
    def delta_usd(self) -> Decimal:
        return self.grant_delta_usd + self.paid_delta_usd

    @property
    def balance_after_usd(self) -> Decimal:
        return self.grant_balance_after_usd + self.paid_balance_after_usd

    def __str__(self):
        return f"{self.account} {self.kind} {self.delta_usd} ({self.idempotency_key})"
