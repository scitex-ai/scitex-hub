"""Model one hour of paid requests per workload, with no external calls."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.infra.spend_app.credits import capacity, config, price_table


class Command(BaseCommand):
    help = "Estimate FIFO waits and proposed fixed fees from existing measurements."

    def add_arguments(self, parser):
        parser.add_argument("--workers", type=int, default=4)
        parser.add_argument("--rates", type=float, nargs="+", default=[0.5, 2, 5])
        parser.add_argument("--samples", type=Path, default=price_table.BASELINE_PATH)
        parser.add_argument("--seed", type=int, default=42)

    def handle(self, **options):
        try:
            result = capacity.report(
                price_table.load_samples(options["samples"]),
                workers=options["workers"],
                rates=options["rates"],
                seed=options["seed"],
                current_fees=config.operation_fees(),
            )
        except (ValueError, OSError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        return json.dumps(result, indent=2)
