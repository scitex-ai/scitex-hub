"""Reproducible simulations with no live usage or billing."""

import json
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command

from apps.infra.spend_app.credits.capacity import report, simulate

SAMPLE = {"wall_seconds": 1, "cpu_seconds": 1}


def test_queue_grows_above_capacity_and_recovers_with_workers():
    args = {
        "measurements": [SAMPLE],
        "per_second": 2,
        "fee": Decimal("0.01"),
        "seconds": 200,
    }
    slow = simulate(workers=1, **args)
    fast = simulate(workers=6, **args)
    assert slow == simulate(workers=1, **args)
    assert slow["arrivals"] == fast["arrivals"]
    assert slow["overloaded"] and not fast["overloaded"]
    assert slow["unfinished"] > fast["unfinished"]
    assert slow["p95_wait_seconds"] > fast["p95_wait_seconds"]
    assert Decimal(slow["eventual_fixed_fees_usd"]) == slow["arrivals"] * args["fee"]


def test_peak_and_configured_price_are_both_floors():
    samples = {
        "operations": {
            "rare": [SAMPLE] * 20 + [dict(SAMPLE, egress_bytes=10**10)],
            "fixed": [SAMPLE],
        }
    }
    rows = report(samples, rates=[1], workers=2, current_fees={"fixed": Decimal("2")})[
        "operations"
    ]
    fees = {r["operation_id"]: Decimal(r["scenario_fee_usd"]) for r in rows}
    assert fees["rare"] >= Decimal("0.60")
    assert fees["fixed"] == Decimal("2")


@pytest.mark.parametrize("rate", [0, -1, float("inf"), float("nan"), 1e9])
def test_invalid_loads_are_rejected(rate):
    with pytest.raises(ValueError):
        simulate([SAMPLE], per_second=rate, workers=1, fee=Decimal("0"))


def test_command_uses_baseline_without_database():
    out = StringIO()
    call_command("api_capacity", "--rates", "0.5", stdout=out)
    result = json.loads(out.getvalue())
    assert result["operations"]
    assert result["fixed_fee_only"]
