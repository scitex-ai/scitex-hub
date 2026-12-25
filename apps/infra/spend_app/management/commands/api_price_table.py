"""``manage.py api_price_table``: propose per-API fees from measured cost.

Reads the spend ledger (last ``--days``) and the committed baseline of
representative measurements, prices each call at the catalog rate card, and
prints a Markdown table plus (``--json``) a machine-readable copy. It never
changes a fee. ``--check`` exits 1 if a configured fee is below p95 cost.

Examples::

    manage.py api_price_table
    manage.py api_price_table --json price_table.json --check
    manage.py api_price_table --samples bench.json --write-baseline
"""

from __future__ import annotations

import json
import shutil
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.infra.spend_app.credits import price_table


class Command(BaseCommand):
    help = "Propose per-API fees from measured cost (a proposal; no fee is changed)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days", type=int, default=30, help="Ledger window in days."
        )
        parser.add_argument(
            "--samples",
            default=str(price_table.BASELINE_PATH),
            help="Samples JSON (default: the committed baseline).",
        )
        parser.add_argument(
            "--write-baseline",
            action="store_true",
            help="Copy --samples over the committed baseline, then report.",
        )
        parser.add_argument("--no-ledger", action="store_true", help="Baseline only.")
        parser.add_argument("--minimum", default=str(price_table.DEFAULT_MINIMUM_USD))
        parser.add_argument(
            "--margin", default=None, help="Default: 1 + catalog PAYG margin."
        )
        parser.add_argument("--step", default=str(price_table.DEFAULT_STEP_USD))
        parser.add_argument(
            "--json", dest="json_path", default="", help="Also write JSON here."
        )
        parser.add_argument(
            "--check", action="store_true", help="Exit 1 if a fee is below p95 cost."
        )

    def handle(self, *args, **opts):
        samples_path = Path(opts["samples"])
        if opts["write_baseline"] and samples_path != price_table.BASELINE_PATH:
            price_table.load_samples(samples_path)  # refuse a malformed file first
            shutil.copyfile(samples_path, price_table.BASELINE_PATH)
            samples_path = price_table.BASELINE_PATH
        margin = (
            price_table.default_margin()
            if opts["margin"] is None
            else Decimal(opts["margin"])
        )
        minimum, step = Decimal(opts["minimum"]), Decimal(opts["step"])
        samples = price_table.load_samples(samples_path)
        rows = price_table.build_table(
            ledger={}
            if opts["no_ledger"]
            else price_table.ledger_costs(days=opts["days"]),
            baseline=price_table.sample_costs(samples),
            minimum=minimum,
            margin=margin,
            step=step,
        )
        self.stdout.write(
            price_table.to_markdown(rows, margin=margin, minimum=minimum, step=step)
        )
        if opts["json_path"]:
            Path(opts["json_path"]).write_text(
                json.dumps(
                    {
                        "margin": str(margin),
                        "minimum_usd": str(minimum),
                        "step_usd": str(step),
                        "baseline_generated_at": samples.get("generated_at"),
                        "rows": [r.as_dict() for r in rows],
                    },
                    indent=1,
                ),
                encoding="utf-8",
            )
        problems = price_table.fees_below_cost(rows)
        for problem in problems:
            self.stderr.write(problem)
        if opts["check"] and problems:
            raise CommandError(f"{len(problems)} fee(s) below measured cost")
