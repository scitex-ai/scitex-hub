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


def _succeeded(status) -> bool:
    try:
        return 200 <= int(status) < 300
    except (TypeError, ValueError):
        return False


def operation_fee_for(event: dict) -> Decimal:
    """The per-call price of the operation, charged at most once and only when fair.

    The fee is the price of the paid API itself, so it is charged only:

    * to the caller (``payer == "caller"``): a sponsored call is paid by the
      promotion budget, which pays for compute, not for list prices;
    * when the call succeeded (2xx): a refused or failed call costs nothing;
    * on the call event, not on the job-finished event of the same request
      (that one carries a ``job_id`` and books the job's compute only);
    * not when the call ran on the caller's own key to an outside service.
    """
    if event.get("payer") == "promotion" or event.get("job_id"):
        return Decimal("0")
    if not _succeeded(event.get("status")):
        return Decimal("0")
    operation = event.get("operation_id") or ""
    if config.uses_own_key(operation, event.get("user_id")):
        return Decimal("0")
    return config.operation_fee_usd(operation)


def resource_cost_usd(measurement: dict) -> tuple[Decimal, Decimal, Decimal]:
    """``(compute, memory, egress)`` USD of one measured call at the catalog rate card.

    Unrounded, so sub-micro-dollar calls still compare. Compute is CPU-seconds
    (wall-seconds when CPU time was not sampled) at the CPU-Unit-hour rate;
    memory is only the part above the CPU Unit's included GiB
    (``memory_gib_seconds``, when measured) at the memory add-on rate.
    """
    from apps.infra.spend_app.services.catalog import rates

    card = rates()
    seconds = _num(measurement.get("cpu_seconds")) or _num(
        measurement.get("wall_seconds")
    )
    compute = seconds / SECONDS_PER_HOUR * card.cpu_unit_hour_usd
    extra_gib_s = max(
        _num(measurement.get("memory_gib_seconds")) - seconds * card.gib_per_cpu_unit,
        Decimal("0"),
    )
    memory = extra_gib_s / SECONDS_PER_HOUR * card.memory_addon_gib_hour_usd
    egress = _num(measurement.get("egress_bytes")) / BYTES_PER_GB * card.egress_gb_usd
    return compute, memory, egress


def price_event(event: dict) -> tuple[Decimal, dict]:
    """``(usd, breakdown)`` for one meter event. Pure apart from reading the catalog."""
    from apps.infra.spend_app.services.catalog import rates

    card = rates()
    seconds = _num(event.get("cpu_seconds")) or _num(event.get("wall_seconds"))
    compute, _memory, egress = resource_cost_usd(
        {k: v for k, v in event.items() if k != "memory_gib_seconds"}
    )
    fee = operation_fee_for(event)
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


def free_of_charge(breakdown: dict) -> tuple[Decimal, dict]:
    """``(0, breakdown)`` of an event that ended by a fault on our side.

    The measured seconds stay (they were used); every amount is zero.
    """
    zero = dict.fromkeys(("compute_usd", "egress_usd", "operation_fee_usd"), "0")
    return Decimal("0"), {**breakdown, **zero, "fault": "server"}


__all__ = [
    "free_of_charge",
    "operation_fee_for",
    "price_event",
    "resource_cost_usd",
]
