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
* purchased credit is NOT refundable (operator 2026-12-04, uid 417). The money
  can still go back through a chargeback (dispute) or a refund made against
  fraud (e.g. after a Stripe early fraud warning); the credit it bought then
  goes too. A dispute HOLDS the disputed share at once (:func:`apply_dispute`)
  and gives it back if the dispute is won; a refund removes the refunded share
  (:func:`apply_refund`). The balance never goes negative; a shortfall is
  recorded instead.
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


def _metadata(user, pack: config.CreditPack, buyer) -> dict:
    metadata = {
        "kind": KIND,
        "user_pk": str(user.pk),
        "pack_id": pack.id,
        "credit_usd": str(pack.credit_usd),
        "currency": pack.currency,
        "unit_amount": str(pack.unit_amount),
    }
    if buyer.pk != user.pk:
        # Who paid, when the credit goes to another account (an organisation's
        # administrator buying for its service account).
        metadata["buyer_pk"] = str(buyer.pk)
    return metadata


def session_parameters(
    user,
    pack: config.CreditPack,
    *,
    success_url: str,
    cancel_url: str,
    buyer=None,
) -> dict:
    """The Checkout Session we ask Stripe for (pure, so it is testable offline).

    ``user`` is the account credited; ``buyer`` (default ``user``) the person
    paying, to whose email Stripe sends the receipt.
    """
    buyer = buyer or user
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
        "customer_email": getattr(buyer, "email", "") or None,
        "client_reference_id": str(user.pk),
        "metadata": _metadata(user, pack, buyer),
        # Copied to the PaymentIntent so a refund or dispute maps back to the pack.
        "payment_intent_data": {"metadata": _metadata(user, pack, buyer)},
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
    buyer=None,
) -> str:
    """Create the hosted payment page for ``pack_id`` and return its URL.

    The credit goes to ``user``. ``buyer`` (default ``user``) is the signed-in
    person paying: their email must be verified and the payment-page limits
    count them, so an organisation's administrator can buy for the
    organisation's service account, which has no email and never signs in.
    """
    buyer = buyer or user
    if not config.purchases_enabled():
        raise PurchaseUnavailable("Credit purchases are not open yet.")
    pack = config.pack(pack_id)
    if pack is None:
        raise PurchaseUnavailable(f"Unknown credit pack {pack_id!r}.")
    if not grants.is_email_verified(buyer):
        raise PurchaseUnavailable("Verify your email address before buying credit.")
    check_checkout_rate(buyer, client_ip)
    session = stripe_client.checkout.Session.create(
        **session_parameters(
            user, pack, success_url=success_url, cancel_url=cancel_url, buyer=buyer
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


def _share(purchase_entry, part: int, whole: int) -> Decimal:
    """The credit bought by ``part`` of a payment of ``whole`` (minor units)."""
    return (purchase_entry.paid_delta_usd * min(part, whole) / whole).quantize(
        Decimal("0.000001"), rounding=ROUND_DOWN
    )


def _taken_back_so_far(purchase_entry) -> Decimal:
    """Credit of this purchase already taken back (holds and refunds, minus releases)."""
    from ..credit_models import CreditEntry

    return sum(
        (
            Decimal(str(e.detail.get("reversed_usd", "0")))
            for e in CreditEntry.objects.filter(
                account_id=purchase_entry.account_id,
                kind=CreditEntry.Kind.ADJUSTMENT,
                detail__refund_of=purchase_entry.idempotency_key,
            )
        ),
        Decimal("0"),
    )


def _take_back(purchase_entry, *, target_total, idempotency_key, detail):
    """Take back credit until ``target_total`` of this purchase has been taken back.

    Runs under the account row lock, so concurrent events for one purchase
    serialise. Never makes the balance negative: what the customer already
    spent is recorded as ``shortfall_usd``. Returns the new entry or ``None``.
    """
    from ..credit_models import CreditAccount, CreditEntry

    with transaction.atomic():
        account = CreditAccount.objects.select_for_update().get(
            pk=purchase_entry.account_id
        )
        to_take = target_total - _taken_back_so_far(purchase_entry)
        if to_take <= 0:
            return None
        available = min(to_take, account.paid_balance_usd)
        entry, created = ledger.append(
            account,
            kind=CreditEntry.Kind.ADJUSTMENT,
            idempotency_key=idempotency_key,
            paid_delta=-available,
            detail={
                **detail,
                "refund_of": purchase_entry.idempotency_key,
                "reversed_usd": str(to_take),
                "removed_usd": str(available),
                **(
                    {"shortfall_usd": str(to_take - available)}
                    if available < to_take
                    else {}
                ),
            },
        )
    if created:
        logger.warning(
            "%s took back %s USD of credit from account %s",
            idempotency_key,
            available,
            account.pk,
        )
    return entry


def apply_refund(charge):
    """Take back the refunded share of a pack's credit (``charge.refunded``).

    Purchased credit is not refundable, so a refund only happens against fraud
    (or by Stripe itself); the credit must not outlive the money.
    ``amount_refunded`` is cumulative: the target is credit x refunded / amount,
    minus whatever a dispute hold or an earlier refund already took back.
    Idempotent per ``(charge, amount_refunded)``.
    """
    purchase_entry = _purchase_for_intent(_field(charge, "payment_intent") or "")
    amount = int(_field(charge, "amount") or 0)
    refunded = int(_field(charge, "amount_refunded") or 0)
    if purchase_entry is None or amount <= 0 or refunded <= 0:
        return None
    return _take_back(
        purchase_entry,
        target_total=_share(purchase_entry, refunded, amount),
        idempotency_key=f"refund:{_field(charge, 'id')}:{refunded}",
        detail={
            "charge": _field(charge, "id"),
            "amount_refunded": refunded,
            "amount": amount,
            "currency": _field(charge, "currency"),
        },
    )


def apply_dispute(dispute, *, closed: bool = False):
    """Hold the disputed share of a pack's credit; release it if the dispute is won.

    ``charge.dispute.created``: Stripe withdraws the disputed amount at once,
    so the credit it bought is held at once (and the operator is alerted).
    ``charge.dispute.closed`` with status ``won``: what the hold removed comes
    back. Lost: nothing more to do. Idempotent per dispute and step.
    """
    from ..credit_models import CreditEntry

    status = _field(dispute, "status") or ""
    logger.error(
        "Stripe dispute %s %s on charge %s (%s %s, reason %s, status %s)%s",
        _field(dispute, "id"),
        "closed" if closed else "opened",
        _field(dispute, "charge"),
        _field(dispute, "amount"),
        _field(dispute, "currency"),
        _field(dispute, "reason"),
        status,
        "" if closed else ": answer it in the Stripe Dashboard before the deadline",
    )
    purchase_entry = _purchase_for_intent(_field(dispute, "payment_intent") or "")
    if purchase_entry is None:
        return None
    hold_key = f"dispute-hold:{_field(dispute, 'id')}"
    if not closed:
        whole = int((purchase_entry.detail or {}).get("amount_total") or 0)
        if whole <= 0:
            return None
        disputed = _share(purchase_entry, int(_field(dispute, "amount") or 0), whole)
        return _take_back(
            purchase_entry,
            target_total=_taken_back_so_far(purchase_entry) + disputed,
            idempotency_key=hold_key,
            detail={
                "dispute": _field(dispute, "id"),
                "charge": _field(dispute, "charge"),
            },
        )
    if status != "won":
        return None
    hold = CreditEntry.objects.filter(idempotency_key=hold_key).first()
    if hold is None:
        return None
    entry, _ = ledger.append(
        hold.account,
        kind=CreditEntry.Kind.ADJUSTMENT,
        idempotency_key=f"dispute-release:{_field(dispute, 'id')}",
        paid_delta=-hold.paid_delta_usd,
        detail={
            "dispute": _field(dispute, "id"),
            "refund_of": purchase_entry.idempotency_key,
            # Undo the hold in the taken-back total, so a later refund is exact.
            "reversed_usd": str(-Decimal(str(hold.detail.get("reversed_usd", "0")))),
            "released_usd": str(-hold.paid_delta_usd),
        },
    )
    return entry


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
    "apply_dispute",
    "receipts",
    "session_parameters",
    "start_checkout",
]
