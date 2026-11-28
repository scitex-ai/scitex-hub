"""Buy a credit pack: ONE-TIME Stripe Checkout payment, TEST keys only, flag OFF by default.

No subscription, no saved card, no recurring charge. The customer pays once on
Stripe's hosted page; the credit is added when Stripe says the session is
PAID, from either path, idempotently (key ``purchase:<checkout session id>``):

* the signed ``checkout.session.completed`` webhook (``stripe_provider``), or
* the browser's return, read BACK from Stripe (:func:`complete_from_return`),
  for deployments the webhook cannot reach (dev behind Cloudflare Access).

The pack's credit and price are written into the session's metadata by the
server when the session is created; the amount Stripe collected must equal
that price or nothing is credited.
"""

from __future__ import annotations

import logging
import uuid
from decimal import Decimal

from . import config, ledger

logger = logging.getLogger("scitex")

CURRENCY = "usd"
KIND = "credit_pack"


class PurchaseUnavailable(Exception):
    """Purchases are off, the key is not a test key, or the pack is unknown."""


def _field(obj, name, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _cents(usd: Decimal) -> int:
    return int((Decimal(usd) * 100).to_integral_value())


def start_checkout(
    user, pack_id: str, *, stripe_client, success_url: str, cancel_url: str
) -> str:
    """Create the hosted payment page for ``pack_id`` and return its URL."""
    if not config.purchases_enabled():
        raise PurchaseUnavailable("Credit purchases are not open yet.")
    pack = config.pack(pack_id)
    if pack is None:
        raise PurchaseUnavailable(f"Unknown credit pack {pack_id!r}.")
    session = stripe_client.checkout.Session.create(
        mode="payment",
        line_items=[
            {
                "quantity": 1,
                "price_data": {
                    "currency": CURRENCY,
                    "unit_amount": _cents(pack.price_usd),
                    "product_data": {"name": f"SciTeX credit — {pack.credit_usd} USD"},
                },
            }
        ],
        # A receipt and an invoice the customer can open later.
        invoice_creation={"enabled": True},
        customer_email=getattr(user, "email", "") or None,
        client_reference_id=str(user.pk),
        metadata={
            "kind": KIND,
            "user_pk": str(user.pk),
            "pack_id": pack.id,
            "credit_usd": str(pack.credit_usd),
            "price_cents": str(_cents(pack.price_usd)),
        },
        success_url=success_url,
        cancel_url=cancel_url,
        # One session per click; only a PAID session ever credits anything.
        idempotency_key=f"scitex-pack-{user.pk}-{pack.id}-{uuid.uuid4().hex}",
    )
    return _field(session, "url")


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
    expected = int(_field(metadata, "price_cents") or -1)
    if (
        int(_field(session, "amount_total") or 0) != expected
        or _field(session, "currency") != CURRENCY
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
            "amount_total_cents": expected,
            "currency": CURRENCY,
            "payment_intent": _field(session, "payment_intent"),
            "invoice": _field(session, "invoice"),
            "livemode": bool(_field(session, "livemode")),
        },
    )
    if created:
        logger.info("Credited pack %s to user %s", _field(metadata, "pack_id"), user.pk)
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
    "PurchaseUnavailable",
    "apply_paid_session",
    "complete_from_return",
    "receipts",
    "start_checkout",
]
