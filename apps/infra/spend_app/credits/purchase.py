"""Buy a credit pack: ONE-TIME Stripe Checkout payment, TEST keys only, flag OFF by default.

No subscription, no saved card, no recurring charge. The customer pays once on
Stripe's hosted page; the credit is added when Stripe says the session is
PAID, from either path, idempotently (key ``purchase:<checkout session id>``):

* the signed ``checkout.session.completed`` webhook (``stripe_provider``), or
* the browser's return, read BACK from Stripe (:func:`complete_from_return`),
  for deployments the webhook cannot reach (dev behind Cloudflare Access).

The pack's credit and price are written into the session's metadata by the
server when the session is created; the amount AND currency Stripe collected
must equal that price or nothing is credited.

Packs are priced in JPY (a zero-decimal currency: ``unit_amount`` is yen) or,
for legacy rows, USD cents; the credit added is always ``credit_usd`` of
ledger credit.

Account-safety measures (see the operator's Stripe readiness runbook):

* only an email-verified, signed-in account can open a payment page, and only
  a few per hour/day per account and per IP (:func:`check_checkout_rate`),
  following https://docs.stripe.com/disputes/prevention/card-testing;
* card only, with 3D Secure requested on every payment (Japan's EMV 3-D
  Secure mandate, https://support.stripe.com/questions/3ds-mandate-in-japan);
  the page expires after 30 minutes, Stripe's minimum;
* a refund (``charge.refunded``) removes the refunded share of the credit
  (:func:`apply_refund`); a dispute is logged as an error (:func:`note_dispute`).
"""

from __future__ import annotations

import logging
import time
import uuid
from decimal import ROUND_DOWN, Decimal

from django.core.cache import cache
from django.db import transaction

from . import config, grants, ledger

logger = logging.getLogger("scitex")

KIND = "credit_pack"
#: Stripe's minimum Checkout Session lifetime; a stale page cannot be paid later.
SESSION_LIFETIME_SECONDS = 30 * 60
HOUR_SECONDS = 60 * 60
DAY_SECONDS = 24 * HOUR_SECONDS


class PurchaseUnavailable(Exception):
    """Purchases are off, the key is not a test key, or the pack is unknown."""


class CheckoutRateLimited(PurchaseUnavailable):
    """Too many payment pages opened recently (card-testing defence)."""


def _field(obj, name, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _bump(key: str, window_seconds: int) -> int:
    """Count one attempt in a fixed window; returns the count including this one."""
    if cache.add(key, 1, window_seconds):
        return 1
    try:
        return cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.add(key, 1, window_seconds)
        return 1


def check_checkout_rate(user, client_ip: str = "") -> None:
    """Refuse when this account or IP opened too many payment pages recently.

    Every attempt counts, paid or not: card testers open many sessions and
    pay few. Raises :class:`CheckoutRateLimited` BEFORE Stripe is called.
    """
    limits = config.checkout_limits()
    now = time.time()
    hour, day = int(now // HOUR_SECONDS), int(now // DAY_SECONDS)
    counters = [
        (
            f"credits:checkout:u:{user.pk}:h{hour}",
            HOUR_SECONDS,
            limits["per_user_hour"],
        ),
        (f"credits:checkout:u:{user.pk}:d{day}", DAY_SECONDS, limits["per_user_day"]),
    ]
    if client_ip:
        counters.append(
            (
                f"credits:checkout:ip:{client_ip}:h{hour}",
                HOUR_SECONDS,
                limits["per_ip_hour"],
            )
        )
    over = [key for key, window, cap in counters if _bump(key, window) > int(cap)]
    if over:
        logger.warning(
            "credit checkout rate limit hit for user %s (%s)", user.pk, ", ".join(over)
        )
        raise CheckoutRateLimited(
            "Too many payment attempts. Please wait an hour and try again, or contact us."
        )


def _metadata(user, pack: config.CreditPack) -> dict:
    return {
        "kind": KIND,
        "user_pk": str(user.pk),
        "pack_id": pack.id,
        "credit_usd": str(pack.credit_usd),
        "currency": pack.currency,
        "unit_amount": str(pack.unit_amount),
    }


def session_parameters(
    user, pack: config.CreditPack, *, success_url: str, cancel_url: str
) -> dict:
    """The Checkout Session we ask Stripe for (pure, so it is testable offline)."""
    return {
        "mode": "payment",
        # Card only: completion is synchronous (payment_status "paid"), with no
        # voucher or bank-transfer flow that completes days later.
        # (Stripe API 2026-09-30 removed ``payment_method_types`` on Checkout
        # Sessions; ``allowed_payment_method_types`` limits the session instead.)
        "allowed_payment_method_types": ["card"],
        "payment_method_options": {"card": {"request_three_d_secure": "any"}},
        "line_items": [
            {
                "quantity": 1,
                "price_data": {
                    "currency": pack.currency,
                    "unit_amount": pack.unit_amount,
                    "product_data": {
                        "name": f"SciTeX Cloud usage credit ({pack.credit_usd} USD)",
                        "description": (
                            "Prepaid usage credit for SciTeX Cloud metered services "
                            "only. Not transferable and not redeemable for cash."
                        ),
                    },
                },
            }
        ],
        "submit_type": "pay",
        "expires_at": int(time.time()) + SESSION_LIFETIME_SECONDS,
        # A receipt and an invoice the customer can open later.
        "invoice_creation": {"enabled": True},
        "customer_email": getattr(user, "email", "") or None,
        "client_reference_id": str(user.pk),
        "metadata": _metadata(user, pack),
        # Copied to the PaymentIntent so a refund or dispute maps back to the pack.
        "payment_intent_data": {"metadata": _metadata(user, pack)},
        "success_url": success_url,
        "cancel_url": cancel_url,
    }


def start_checkout(
    user,
    pack_id: str,
    *,
    stripe_client,
    success_url: str,
    cancel_url: str,
    client_ip: str = "",
) -> str:
    """Create the hosted payment page for ``pack_id`` and return its URL."""
    if not config.purchases_enabled():
        raise PurchaseUnavailable("Credit purchases are not open yet.")
    pack = config.pack(pack_id)
    if pack is None:
        raise PurchaseUnavailable(f"Unknown credit pack {pack_id!r}.")
    if not grants.is_email_verified(user):
        raise PurchaseUnavailable("Verify your email address before buying credit.")
    check_checkout_rate(user, client_ip)
    session = stripe_client.checkout.Session.create(
        **session_parameters(
            user, pack, success_url=success_url, cancel_url=cancel_url
        ),
        # One session per click; only a PAID session ever credits anything.
        idempotency_key=f"scitex-pack-{user.pk}-{pack.id}-{uuid.uuid4().hex}",
    )
    return _field(session, "url")


def _expected_charge(metadata) -> tuple[int, str]:
    """``(amount, currency)`` the server priced the session at (legacy rows: USD cents)."""
    if _field(metadata, "unit_amount") not in (None, ""):
        return int(_field(metadata, "unit_amount")), str(_field(metadata, "currency"))
    return int(_field(metadata, "price_cents") or -1), "usd"


def apply_paid_session(session):
    """Credit a PAID credit-pack session. Returns the entry, or ``None`` if not applicable."""
    from django.contrib.auth import get_user_model

    metadata = _field(session, "metadata") or {}
    if _field(session, "mode") != "payment" or _field(metadata, "kind") != KIND:
        return None
    if _field(session, "payment_status") != "paid":
        return None
    user = (
        get_user_model()
        .objects.filter(pk=int(_field(session, "client_reference_id") or 0))
        .first()
    )
    if user is None or str(user.pk) != str(_field(metadata, "user_pk")):
        logger.error(
            "credit-pack session %s does not map to a user", _field(session, "id")
        )
        return None
    expected, currency = _expected_charge(metadata)
    if (
        int(_field(session, "amount_total") or 0) != expected
        or _field(session, "currency") != currency
    ):
        logger.error(
            "credit-pack session %s amount/currency mismatch; not credited",
            _field(session, "id"),
        )
        return None
    entry, created = ledger.purchase(
        user,
        Decimal(str(_field(metadata, "credit_usd"))),
        idempotency_key=f"purchase:{_field(session, 'id')}",
        detail={
            "checkout_session": _field(session, "id"),
            "pack_id": _field(metadata, "pack_id"),
            "amount_total": expected,
            "currency": currency,
            "payment_intent": _field(session, "payment_intent"),
            "invoice": _field(session, "invoice"),
            "livemode": bool(_field(session, "livemode")),
        },
    )
    if created:
        logger.info("Credited pack %s to user %s", _field(metadata, "pack_id"), user.pk)
    return entry


def _purchase_for_intent(payment_intent_id: str):
    from ..credit_models import CreditEntry

    if not payment_intent_id:
        return None
    return CreditEntry.objects.filter(
        kind=CreditEntry.Kind.PURCHASE, detail__payment_intent=payment_intent_id
    ).first()


def apply_refund(charge):
    """Remove the refunded share of a pack's credit (``charge.refunded``).

    ``amount_refunded`` is cumulative, so each event reverses only what earlier
    events did not: target = credit x amount_refunded / amount. If the customer
    already spent the credit, what is left is removed and the rest recorded as
    ``shortfall_usd`` (the balance never goes negative). Idempotent per
    ``(charge, amount_refunded)``. Returns the new entry or ``None``.
    """
    from ..credit_models import CreditAccount

    purchase_entry = _purchase_for_intent(_field(charge, "payment_intent") or "")
    if purchase_entry is None:
        return None
    amount = int(_field(charge, "amount") or 0)
    refunded = int(_field(charge, "amount_refunded") or 0)
    if amount <= 0 or refunded <= 0:
        return None
    credit = purchase_entry.paid_delta_usd
    target = (credit * min(refunded, amount) / amount).quantize(
        Decimal("0.000001"), rounding=ROUND_DOWN
    )
    # Lock the account first, so two refund events for one charge serialise and
    # the second one sees what the first reversed.
    with transaction.atomic():
        account = CreditAccount.objects.select_for_update().get(
            pk=purchase_entry.account_id
        )
        return _reverse_locked(
            account, purchase_entry, charge, target, refunded, amount
        )


def _reverse_locked(account, purchase_entry, charge, target, refunded, amount):
    from ..credit_models import CreditEntry

    reversed_so_far = sum(
        (
            Decimal(str(e.detail.get("reversed_usd", "0")))
            for e in CreditEntry.objects.filter(
                account=purchase_entry.account,
                kind=CreditEntry.Kind.ADJUSTMENT,
                detail__refund_of=purchase_entry.idempotency_key,
            )
        ),
        Decimal("0"),
    )
    to_reverse = target - reversed_so_far
    if to_reverse <= 0:
        return None
    available = min(to_reverse, account.paid_balance_usd)
    entry, created = ledger.append(
        account,
        kind=CreditEntry.Kind.ADJUSTMENT,
        idempotency_key=f"refund:{_field(charge, 'id')}:{refunded}",
        paid_delta=-available,
        detail={
            "refund_of": purchase_entry.idempotency_key,
            "charge": _field(charge, "id"),
            "amount_refunded": refunded,
            "amount": amount,
            "currency": _field(charge, "currency"),
            "reversed_usd": str(to_reverse),
            **(
                {"shortfall_usd": str(to_reverse - available)}
                if available < to_reverse
                else {}
            ),
        },
    )
    if created:
        logger.info(
            "Refund on %s removed %s USD of credit from account %s",
            _field(charge, "id"),
            available,
            account.pk,
        )
    return entry


def note_dispute(dispute) -> None:
    """A chargeback was opened: tell the operator loudly (no automatic action)."""
    logger.error(
        "Stripe dispute %s opened on charge %s (%s %s, reason %s): answer it in the "
        "Stripe Dashboard before the deadline",
        _field(dispute, "id"),
        _field(dispute, "charge"),
        _field(dispute, "amount"),
        _field(dispute, "currency"),
        _field(dispute, "reason"),
    )


def complete_from_return(user, session_id: str, *, stripe_client):
    """Read the returned session back from Stripe and credit it if it is this user's and paid."""
    if not session_id or not session_id.startswith("cs_"):
        return None
    session = stripe_client.checkout.Session.retrieve(session_id)
    if str(_field(session, "client_reference_id") or "") != str(user.pk):
        raise PurchaseUnavailable("That payment does not belong to this account.")
    return apply_paid_session(session)


def receipts(user, *, stripe_client, limit: int = 20) -> list[dict]:
    """Receipt/invoice links for this user's credited purchases, read from Stripe."""
    from ..credit_models import CreditEntry

    rows = []
    for entry in CreditEntry.objects.filter(
        account__user=user, kind=CreditEntry.Kind.PURCHASE
    )[:limit]:
        detail = entry.detail or {}
        row = {
            "entry": entry,
            "hosted_invoice_url": "",
            "invoice_pdf": "",
            "receipt_url": "",
        }
        # Stripe finalizes the invoice AFTER the session completes, so the id
        # recorded when the credit was added is often still empty: read it again.
        invoice_id = detail.get("invoice")
        if not invoice_id and detail.get("checkout_session"):
            session = stripe_client.checkout.Session.retrieve(
                detail["checkout_session"]
            )
            invoice_id = _field(session, "invoice")
        if invoice_id:
            invoice = stripe_client.Invoice.retrieve(invoice_id)
            row["hosted_invoice_url"] = _field(invoice, "hosted_invoice_url") or ""
            row["invoice_pdf"] = _field(invoice, "invoice_pdf") or ""
        if detail.get("payment_intent"):
            intent = stripe_client.PaymentIntent.retrieve(
                detail["payment_intent"], expand=["latest_charge"]
            )
            row["receipt_url"] = (
                _field(_field(intent, "latest_charge"), "receipt_url") or ""
            )
        rows.append(row)
    return rows


__all__ = [
    "CheckoutRateLimited",
    "PurchaseUnavailable",
    "apply_paid_session",
    "apply_refund",
    "check_checkout_rate",
    "complete_from_return",
    "note_dispute",
    "receipts",
    "session_parameters",
    "start_checkout",
]
