"""``manage.py credit_unused_paid_balance``: unused purchased credit at reference dates.

The figure the prepaid-payment-instrument rules (資金決済法) look at on March 31
and September 30: purchased credit not yet used at the end of that day (JST),
rebuilt from the hash-chained ledger (see ``spend_app.credits.unused_balance``).
Free grants and plan credit are excluded. Exits 1 when the ledger up to the
cut-off fails its chain check or the two totals disagree.

Examples::

    manage.py credit_unused_paid_balance                    # the last reference date
    manage.py credit_unused_paid_balance --date 2027-03-31
    manage.py credit_unused_paid_balance --all --json
"""

from __future__ import annotations

import json
from datetime import date, datetime

from django.core.management.base import BaseCommand, CommandError

from apps.infra.spend_app.credit_models import CreditEntry
from apps.infra.spend_app.credits import unused_balance


class Command(BaseCommand):
    help = (
        "Unused purchased credit at a reference date (Mar 31 / Sep 30, end of day "
        "JST), from the hash-chained ledger."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            help="Reference date YYYY-MM-DD (default: the last Mar 31 / Sep 30 passed).",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Every Mar 31 / Sep 30 since the first ledger entry.",
        )
        parser.add_argument("--json", action="store_true", help="Print JSON.")

    def _dates(self, opts) -> list[date]:
        if opts["date"] and opts["all"]:
            raise CommandError("use --date or --all, not both")
        if opts["date"]:
            try:
                return [date.fromisoformat(opts["date"])]
            except ValueError as exc:
                raise CommandError(f"--date must be YYYY-MM-DD: {exc}") from None
        if opts["all"]:
            first = CreditEntry.objects.order_by("created_at").first()
            today = datetime.now(unused_balance.JST).date()
            if first is None:
                return []
            start = first.created_at.astimezone(unused_balance.JST).date()
            return unused_balance.reference_dates(start, today)
        return [unused_balance.latest_passed_reference_date()]

    def handle(self, *args, **opts):
        reports = [unused_balance.unused_paid_balance(d) for d in self._dates(opts)]
        if opts["json"]:
            self.stdout.write(json.dumps([r.as_dict() for r in reports], indent=2))
        else:
            for r in reports:
                state = "ok" if r.consistent else "INCONSISTENT"
                self.stdout.write(
                    f"{r.reference_date}  unused purchased credit USD "
                    f"{r.unused_paid_usd}  accounts {r.accounts_with_balance}  "
                    f"ledger {state}"
                )
                for problem in r.problems:
                    self.stdout.write(f"  {problem}")
        if any(not r.consistent for r in reports):
            raise CommandError("the ledger failed its check; see the problems above")
