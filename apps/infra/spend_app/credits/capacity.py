"""Offline, single-workload FIFO scenarios. No API calls or ledger writes."""

import heapq
import math
import random
from decimal import Decimal

from . import price_table as prices


def simulate(measurements, *, per_second, workers, fee, seed=42, seconds=3600):
    """Replay random measured service times against Poisson arrivals.

    One isolated CPU slot per worker. Charge a slot for at least the measured
    CPU time, even if the benchmark used several threads. All arrivals finish
    eventually. The drain time shows how far past the window that takes.
    """
    if not measurements or not math.isfinite(per_second) or per_second <= 0:
        raise ValueError("Need samples and a positive finite arrival rate")
    if workers < 1 or seconds <= 0 or not math.isfinite(seconds):
        raise ValueError("Need workers and a positive simulation window")
    if per_second * seconds > 1_000_000 or workers > 10_000:
        raise ValueError(
            "Reduce the scenario to at most 1M expected arrivals and 10k slots"
        )
    durations = []
    for sample in measurements:
        wall = float(sample["wall_seconds"])
        cpu = float(sample["cpu_seconds"])
        if not (0 < wall < math.inf and 0 <= cpu < math.inf):
            raise ValueError("Invalid measured duration")
        durations.append(max(wall, cpu))
    arrivals = random.Random(seed)
    service = random.Random(seed + 1)
    free = [0.0] * workers
    waits = []
    now = 0.0
    completed = 0
    while True:
        now += arrivals.expovariate(per_second)
        if now >= seconds:
            break
        start = max(now, free[0])
        finish = start + service.choice(durations)
        heapq.heapreplace(free, finish)
        waits.append(start - now)
        completed += finish <= seconds
    capacity = workers * len(durations) / sum(durations)
    return {
        "requests_per_second": per_second,
        "estimated_capacity_per_second": round(capacity, 3),
        "overloaded": per_second >= capacity,
        "arrivals": len(waits),
        "completed_in_window": completed,
        "unfinished": len(waits) - completed,
        "drain_seconds": round(max(0, max(free) - seconds), 3),
        "p95_wait_seconds": round(prices.quantile(waits, 0.95), 3) if waits else None,
        "eventual_fixed_fees_usd": str(fee * len(waits)),
    }


def report(samples, *, rates, workers, current_fees, seed=42):
    """Guard the p95 proposal with observed peak cost plus margin, retaining existing higher fees."""
    output = []
    margin = prices.default_margin()
    costs = prices.sample_costs(samples)
    for row in prices.build_table(ledger={}, baseline=costs, current_fees=current_fees):
        if not row.samples:
            continue
        peak = max(costs[row.operation_id])
        floor = prices.propose(
            peak,
            minimum=prices.DEFAULT_MINIMUM_USD,
            margin=margin,
            step=prices.DEFAULT_STEP_USD,
        )
        fee = max(row.proposed_usd, floor, row.current_usd or Decimal(0))
        output.append(
            {
                **row.as_dict(),
                "max_observed_cost_usd": str(peak),
                "scenario_fee_usd": str(fee),
                "runs": [
                    simulate(
                        samples["operations"][row.operation_id],
                        per_second=rate,
                        workers=workers,
                        fee=fee,
                        seed=seed,
                    )
                    for rate in rates
                ],
            }
        )
    return {
        "source": samples.get("source"),
        "generated_at": samples.get("generated_at"),
        "workers": workers,
        "seed": seed,
        "seconds": 3600,
        "margin_factor": str(margin),
        "fixed_fee_only": True,
        "operations": output,
    }
