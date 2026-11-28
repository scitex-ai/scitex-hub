"""Refuse a metered call BEFORE it runs when the payer has no credit.

The SDK admission hook (W4) calls :func:`require_credit` for ``payer ==
"caller"`` and turns :class:`InsufficientCredit` into a problem+json response
(``code`` ``host.insufficient_credit``, HTTP 402, with a top-up link). Hub
views can use :func:`problem_payload` for the same body. The SDK is not
imported here: the exception carries plain fields.
"""

from __future__ import annotations

from decimal import Decimal

from django.urls import reverse

from . import grants, ledger


class InsufficientCredit(Exception):
    code = "host.insufficient_credit"
    http_status = 402

    def __init__(self, detail: str, *, link: str, balance_usd: Decimal):
        super().__init__(detail)
        self.detail = detail
        self.link = link
        self.balance_usd = balance_usd


def top_up_url() -> str:
    return reverse("accounts_app:billing")


def require_credit(user, token_id: str = "", operation_id: str = "") -> ledger.Balance:
    """Admit the call if the account has credit; else raise :class:`InsufficientCredit`.

    The monthly free grant is applied lazily here, so a verified Free account
    can make its first call without waiting for a batch job.
    """
    if user is None or not getattr(user, "pk", None):
        raise InsufficientCredit(
            "Sign in or use an API key: metered calls are paid from an account's credit.",
            link=top_up_url(),
            balance_usd=Decimal("0"),
        )
    grants.ensure_monthly_grant(user)
    current = ledger.balance(user)
    if current.total_usd > 0:
        return current
    if not grants.is_email_verified(user):
        detail = (
            "This account has no credit. Verify your email address to receive the "
            "Free plan's monthly credit."
        )
    else:
        detail = (
            "This account has used all of its credit for this month. Add credit "
            "in Billing, or wait for next month's free credit."
        )
    raise InsufficientCredit(detail, link=top_up_url(), balance_usd=current.total_usd)


def problem_payload(exc: InsufficientCredit, *, instance: str = "") -> dict:
    return {
        "type": f"https://scitex.ai/problems/{exc.code}",
        "title": "Insufficient credit",
        "status": exc.http_status,
        "detail": exc.detail,
        "code": exc.code,
        "link": exc.link,
        "balance_usd": str(exc.balance_usd),
        **({"instance": instance} if instance else {}),
    }


__all__ = ["InsufficientCredit", "problem_payload", "require_credit", "top_up_url"]
