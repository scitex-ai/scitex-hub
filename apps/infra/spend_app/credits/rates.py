"""Price one metered event in USD from the catalog rate card.

The unit rates are the catalog's (pricing.json ``rate_card`` via
``spend_app.services.catalog.rates``), not new numbers: the catalog says apps
"follow the metered compute rates like everything else: no separate per-app
fee". An optional per-operation minimum (``settings.CREDITS
['operation_fees_usd']``, empty by default, operator to confirm) is added on top.

* compute: CPU-seconds (wall-seconds when the CPU time was not sampled) at the
  CPU-Unit-hour rate;
* transfer: egress bytes at the per-GB egress rate. The plan's included egress
  allowance is not netted per call; that is a monthly rollup concern.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from . import config

SECONDS_PER_HOUR = Decimal("3600")
BYTES_PER_GB = Decimal("1000000000")
MICRO = Decimal("0.000001")


def _num(value) -> Decimal:
    try:
        return (
            max(Decimal(str(value)), Decimal("0"))
            if value not in (None, "")
            else Decimal("0")
        )
    except (
        Exception
    ):  # a malformed measurement prices as zero, and is logged by the caller
        return Decimal("0")


def price_event(event: dict) -> tuple[Decimal, dict]:
    """``(usd, breakdown)`` for one meter event. Pure apart from reading the catalog."""
    from apps.infra.spend_app.services.catalog import rates

    card = rates()
    seconds = _num(event.get("cpu_seconds")) or _num(event.get("wall_seconds"))
    compute = seconds / SECONDS_PER_HOUR * card.cpu_unit_hour_usd
    egress = _num(event.get("egress_bytes")) / BYTES_PER_GB * card.egress_gb_usd
    fee = config.operation_fee_usd(event.get("operation_id") or "")
    total = (compute + egress + fee).quantize(MICRO, rounding=ROUND_HALF_UP)
    return total, {
        "compute_seconds": str(seconds),
        "compute_usd": str(compute.quantize(MICRO, rounding=ROUND_HALF_UP)),
        "egress_bytes": str(_num(event.get("egress_bytes"))),
        "egress_usd": str(egress.quantize(MICRO, rounding=ROUND_HALF_UP)),
        "operation_fee_usd": str(fee),
        "rate_cpu_unit_hour_usd": str(card.cpu_unit_hour_usd),
        "rate_egress_gb_usd": str(card.egress_gb_usd),
    }


__all__ = ["price_event"]
