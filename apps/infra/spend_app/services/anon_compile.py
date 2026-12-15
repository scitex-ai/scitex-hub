"""Anonymous compile pool: "connect your AI, ask for a paper, get a PDF", no signup.

Operator decisions 2026-12-04 (uids 421-423): keyless; rate limits are the main
control; a 1,000 USD/month hard ceiling with alerts at 50/80/100 % and a daily
soft alert above 50 USD; per IP 3 compiles a day, 1 at a time, 10 pages (the
page/size/runtime caps are the ``pdf-compile-anon`` limits profile in
``settings_api_tier``); Turnstile only after measured abuse. Its own flag,
OFF by default (``settings.ANON_COMPILE["enabled"]``).

How a call flows:

* the SDK lets an anonymous caller in only if the operation's public-tier
  entry does not require a key; the Hub's admission (:func:`admit`) then
  refuses it when the flag is off, the month's ceiling is spent, or the IP has
  used its 3 compiles today or has one running; otherwise it reserves the IP's
  slot and counts the call;
* a signed-in member calling the same operation is NOT sponsored: the call is
  re-rated to the member and paid from their own credit (PDF compile is a paid
  API);
* the meter books each anonymous compile to the promotion account under
  ``usage_kind="anonymous_compile"`` at the list price (the paid-API fee), so
  the pool's USD total counts compiles (:func:`book`).
"""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db.models import Sum
from django.utils import timezone

logger = logging.getLogger("scitex")

USAGE_KIND = "anonymous_compile"
DAY_SECONDS = 24 * 60 * 60

DEFAULTS = {
    "enabled": False,
    "operations": ["writer.compiles.create"],
    "monthly_ceiling_usd": "1000",
    "daily_alert_usd": "50",
    "per_ip_per_day": 3,
    "per_ip_concurrent": 1,
    # How long an IP's running-compile slot is held when no job-finished
    # event arrives to release it (the anon profile's wall limit + queueing).
    "slot_ttl_seconds": 120,
    # Booked per accepted compile; the paid-API fee when one is configured.
    "booked_price_usd": "0.10",
    "signup_url": "/auth/signup/",
}


def cfg() -> dict:
    return {**DEFAULTS, **(getattr(settings, "ANON_COMPILE", {}) or {})}


def enabled() -> bool:
    return bool(cfg()["enabled"])


def covers(operation_id: str) -> bool:
    return operation_id in cfg()["operations"]


def is_anonymous(caller) -> bool:
    return caller is None or getattr(caller, "via", "") == "anonymous"


def _problem(status, code, detail, *, retry_after: int):
    from scitex_sdk.app.api_exec import ApiProblem

    return ApiProblem(
        status,
        code,
        detail,
        retryable=True,
        headers={"Retry-After": str(retry_after)},
        extra={"link": cfg()["signup_url"]},
    )


def _seconds_to_next_utc_day() -> int:
    return int(DAY_SECONDS - (time.time() % DAY_SECONDS)) + 1


def _seconds_to_next_month() -> int:
    now = timezone.now()
    first_next = (now.replace(day=1) + timedelta(days=32)).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    return int((first_next - now).total_seconds()) + 1


def monthly_ceiling_usd() -> Decimal:
    return Decimal(str(cfg()["monthly_ceiling_usd"]))


def ceiling_reached() -> bool:
    from apps.infra.spend_app.credits import promotion

    return promotion.promotion_budget_exhausted(kind=USAGE_KIND)


def _day_key(ip_key: str) -> str:
    return f"anon-compile:day:{int(time.time() // DAY_SECONDS)}:{ip_key}"


def _slot_key(ip_key: str) -> str:
    return f"anon-compile:slot:{ip_key}"


def ip_hash(ip_key: str) -> str:
    """A salted, truncated hash of the client key: logs never hold the raw IP."""
    import hashlib

    salt = getattr(settings, "SECRET_KEY", "")
    return hashlib.sha256(f"{salt}:{ip_key}".encode()).hexdigest()[:16]


def admit(decision, op, caller):
    """The anonymous-pool part of admission. Returns a TierDecision or ``None``.

    Raises the SDK's ``ApiProblem`` to refuse (429 with ``Retry-After`` and a
    signup link). ``None`` means "no opinion" (not this pool's operation).
    """
    if not covers(op.operation_id):
        return None
    if not is_anonymous(caller):
        # A member is never sponsored for a paid API: rate it to them.
        return replace(decision, sponsored=False) if decision.sponsored else None
    if not enabled():
        raise _problem(
            401,
            "api.key_required",
            "Anonymous PDF compiles are not open. Sign up (free) and use an API key.",
            retry_after=_seconds_to_next_utc_day(),
        )
    if ceiling_reached():
        raise _problem(
            429,
            "host.trial_pool_exhausted",
            "This month's free anonymous compiles are used up. Sign up (free, about a "
            "minute) for your own monthly credit: about 10 compiles a month.",
            retry_after=_seconds_to_next_month(),
        )
    ip_key = decision.rate_key or "ip:unknown"
    conf = cfg()
    # The slot is released by the meter (job finished, or the call failed), else
    # it expires: an asynchronous compile holds the IP's slot until then.
    if not cache.add(_slot_key(ip_key), 1, int(conf["slot_ttl_seconds"])):
        raise _problem(
            429,
            "api.rate_limited",
            "One anonymous compile at a time: wait for the running one to finish.",
            retry_after=10,
        )
    day_key = _day_key(ip_key)
    if cache.add(day_key, 1, DAY_SECONDS):
        used = 1
    else:
        used = cache.incr(day_key)
    if used > int(conf["per_ip_per_day"]):
        cache.delete(_slot_key(ip_key))
        raise _problem(
            429,
            "api.rate_limited",
            f"You have used today's {conf['per_ip_per_day']} free anonymous compiles. "
            "Sign up (free) for your own monthly credit, or try again tomorrow.",
            retry_after=_seconds_to_next_utc_day(),
        )
    return None


def release(ip_key: str) -> None:
    """Free the running-compile slot of ``ip_key`` (the anonymous caller's token_id)."""
    if ip_key:
        cache.delete(_slot_key(ip_key))


def is_pool_event(event: dict) -> bool:
    return (
        event.get("payer") == "promotion"
        and not event.get("user_id")
        and covers(event.get("operation_id") or "")
    )


def booked_amount(event: dict, resource_usd: Decimal) -> Decimal:
    """List price for an accepted compile call; the job event adds only its compute."""
    from apps.infra.spend_app.credits import config

    status = event.get("status")
    accepted = isinstance(status, int) and 200 <= status < 300
    if event.get("job_id") or not accepted:
        return resource_usd
    fee = config.operation_fee_usd(event.get("operation_id") or "")
    return resource_usd + (fee if fee > 0 else Decimal(str(cfg()["booked_price_usd"])))


def after_booking(event: dict, ip_key: str) -> None:
    """Release the slot when the compile is over, and raise the daily soft alert."""
    status = event.get("status")
    if event.get("job_id") or not (isinstance(status, int) and 200 <= status < 300):
        release(ip_key)
    _daily_soft_alert()


def spend_today_usd() -> Decimal:
    from apps.infra.spend_app.credit_models import CreditEntry

    start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    total = CreditEntry.objects.filter(
        account__kind="promotion",
        kind=CreditEntry.Kind.PROMOTION,
        usage_kind=USAGE_KIND,
        created_at__gte=start,
    ).aggregate(total=Sum("rated_usd"))["total"]
    return total or Decimal("0")


def _daily_soft_alert() -> None:
    from apps.infra.spend_app.credits import ledger, promotion

    line = Decimal(str(cfg()["daily_alert_usd"]))
    spent = spend_today_usd()
    if line <= 0 or spent <= line:
        return
    day = timezone.now().strftime("%d")
    # One alert per day: PromotionAlert is unique per (month, kind, threshold).
    promotion._alert(
        f"{USAGE_KIND}:daily:{day}", ledger.current_period(), 100, spent, line
    )


__all__ = [
    "DEFAULTS",
    "USAGE_KIND",
    "admit",
    "after_booking",
    "booked_amount",
    "ceiling_reached",
    "covers",
    "enabled",
    "ip_hash",
    "is_pool_event",
    "monthly_ceiling_usd",
    "release",
    "spend_today_usd",
]
