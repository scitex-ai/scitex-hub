"""Per-API price table derived from measured cost (operator 2026-12-04, uid 416).

The table is a PROPOSAL. Nothing here changes a live fee: fees stay in
``settings.CREDITS["operation_fees_usd"]``, set by a person.

Cost of one call = its measured resources at the catalog rate card
(:func:`credits.rates.resource_cost_usd`: CPU-seconds, memory above the CPU
Unit's included GiB, egress), WITHOUT any operation fee. Two sources:

* the spend ledger: every metered call (debit and promotion rows) carries its
  measured ``compute_seconds`` and ``egress_bytes``; the rows of one request
  (the call and its job-finished event) are summed;
* a samples file (the committed baseline, :data:`BASELINE_PATH`): representative
  workloads measured outside the request path, for operations the ledger has
  not seen yet.

Proposed price = max(minimum fee, p95 cost x margin), rounded UP to ``step``.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

from django.utils import timezone

from . import config, rates

#: Committed representative measurements; regenerate with
#: ``manage.py api_price_table --samples <file> --write-baseline``.
BASELINE_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "api_cost_baseline.json"
)

#: Defaults: one cent minimum (about 1.5 yen), the catalog's PAYG margin, one-cent steps.
DEFAULT_MINIMUM_USD = Decimal("0.01")
DEFAULT_STEP_USD = Decimal("0.01")


def default_margin() -> Decimal:
    """1 + the catalog's ``rate_card.payg_margin_pct`` (20 % -> 1.2)."""
    from apps.infra.public_app.pricing import load_pricing

    pct = load_pricing()["rate_card"].get("payg_margin_pct", 0)
    return Decimal(1) + Decimal(str(pct)) / 100


@dataclass(frozen=True)
class Row:
    operation_id: str
    source: str
    samples: int
    p50_usd: Decimal
    p95_usd: Decimal
    proposed_usd: Decimal
    current_usd: Decimal | None

    @property
    def current_covers_cost(self) -> bool | None:
        return None if self.current_usd is None else self.current_usd >= self.p95_usd

    def as_dict(self) -> dict:
        return {
            "operation_id": self.operation_id,
            "source": self.source,
            "samples": self.samples,
            "p50_cost_usd": f"{self.p50_usd:.9f}",
            "p95_cost_usd": f"{self.p95_usd:.9f}",
            "proposed_fee_usd": str(self.proposed_usd),
            "current_fee_usd": None
            if self.current_usd is None
            else str(self.current_usd),
            "current_covers_p95_cost": self.current_covers_cost,
        }


def quantile(values: list[Decimal], q: float) -> Decimal:
    """Nearest-rank quantile (no interpolation: every reported cost was observed)."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("no samples")
    return ordered[max(math.ceil(q * len(ordered)) - 1, 0)]


def cost_of(measurement: dict) -> Decimal:
    """Compute and traffic, plus what an outside service bills us for the call
    (``external_usd`` of a baseline sample; the ledger does not know it)."""
    external = Decimal(str(measurement.get("external_usd") or 0))
    return sum(rates.resource_cost_usd(measurement), external)


def propose(
    p95: Decimal, *, minimum: Decimal, margin: Decimal, step: Decimal
) -> Decimal:
    raw = max(minimum, p95 * margin)
    return (raw / step).to_integral_value(rounding=ROUND_CEILING) * step


def ledger_costs(*, days: int = 30) -> dict[str, list[Decimal]]:
    """Per-request resource cost per operation from the spend ledger (fees excluded)."""
    from ..credit_models import CreditEntry

    since = timezone.now() - timedelta(days=days)
    per_request: dict[tuple[str, str], Decimal] = {}
    rows = CreditEntry.objects.filter(
        kind__in=(CreditEntry.Kind.DEBIT, CreditEntry.Kind.PROMOTION),
        created_at__gte=since,
    ).exclude(operation_id="")
    for entry in rows.only("operation_id", "request_id", "detail"):
        detail = entry.detail or {}
        cost = cost_of(
            {
                "cpu_seconds": detail.get("compute_seconds"),
                "egress_bytes": detail.get("egress_bytes"),
                "memory_gib_seconds": detail.get("memory_gib_seconds"),
            }
        )
        key = (entry.operation_id, entry.request_id or f"entry-{entry.pk}")
        per_request[key] = per_request.get(key, Decimal("0")) + cost
    out: dict[str, list[Decimal]] = {}
    for (operation_id, _), cost in per_request.items():
        out.setdefault(operation_id, []).append(cost)
    return out


def load_samples(path: Path = BASELINE_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sample_costs(samples: dict) -> dict[str, list[Decimal]]:
    return {
        op: [cost_of(m) for m in measurements]
        for op, measurements in (samples.get("operations") or {}).items()
    }


def build_table(
    *,
    ledger: dict[str, list[Decimal]],
    baseline: dict[str, list[Decimal]],
    current_fees: dict[str, Decimal] | None = None,
    minimum: Decimal = DEFAULT_MINIMUM_USD,
    margin: Decimal | None = None,
    step: Decimal = DEFAULT_STEP_USD,
) -> list[Row]:
    """One row per operation that is priced, seen in the ledger, or in the baseline.

    The ledger wins where it has samples (real calls); the baseline fills in.
    """
    margin = default_margin() if margin is None else margin
    fees = (
        {op: config.operation_fee_usd(op) for op in _configured_ops()}
        if current_fees is None
        else current_fees
    )
    rows = []
    for op in sorted(set(ledger) | set(baseline) | set(fees)):
        source, costs = (
            ("ledger", ledger[op]) if ledger.get(op) else ("baseline", baseline.get(op))
        )
        if not costs:
            rows.append(
                Row(
                    op,
                    "unmeasured",
                    0,
                    Decimal("0"),
                    Decimal("0"),
                    Decimal("0"),
                    fees.get(op),
                )
            )
            continue
        p95 = quantile(costs, 0.95)
        rows.append(
            Row(
                operation_id=op,
                source=source,
                samples=len(costs),
                p50_usd=quantile(costs, 0.5),
                p95_usd=p95,
                proposed_usd=propose(p95, minimum=minimum, margin=margin, step=step),
                current_usd=fees.get(op),
            )
        )
    return rows


def _configured_ops() -> list[str]:
    return list((config._raw().get("operation_fees_usd") or {}).keys())


def fees_below_cost(rows: list[Row], *, factor: Decimal = Decimal("1.0")) -> list[str]:
    """Problems: a configured fee below p95 cost x factor, or a priced op never measured."""
    problems = []
    for row in rows:
        if row.current_usd is None:
            continue
        if row.source == "unmeasured":
            problems.append(
                f"{row.operation_id}: priced at {row.current_usd} but never measured"
            )
        elif row.current_usd < row.p95_usd * factor:
            problems.append(
                f"{row.operation_id}: fee {row.current_usd} is below p95 cost "
                f"{row.p95_usd:.9f} x {factor}"
            )
    return problems


def to_markdown(
    rows: list[Row], *, margin: Decimal, minimum: Decimal, step: Decimal
) -> str:
    lines = [
        f"Proposed fee = max({minimum} USD, p95 cost x {margin}), rounded up to {step} USD. "
        "Costs are resources at the catalog rate card, fees excluded. Proposal only.",
        "",
        "| Operation | Source | n | p50 cost (USD) | p95 cost (USD) | Proposed fee (USD) | Current fee (USD) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        current = "—" if r.current_usd is None else str(r.current_usd)
        lines.append(
            f"| `{r.operation_id}` | {r.source} | {r.samples} | {r.p50_usd:.9f} | "
            f"{r.p95_usd:.9f} | {r.proposed_usd} | {current} |"
        )
    return "\n".join(lines) + "\n"


__all__ = [
    "BASELINE_PATH",
    "Row",
    "build_table",
    "cost_of",
    "default_margin",
    "fees_below_cost",
    "ledger_costs",
    "load_samples",
    "propose",
    "quantile",
    "sample_costs",
    "to_markdown",
]
