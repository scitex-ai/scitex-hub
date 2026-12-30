"""Grace for accounts above a LOWERED storage quota. Never deletes anything.

Run after lowering ``SCITEX_HUB_QUOTA_STORAGE_TOTAL_GB`` (or a plan's storage):

    python manage.py grandfather_storage            # dry run: counts only
    python manage.py grandfather_storage --apply    # record the grace

For every active account whose storage (measured exactly as the quota gate
measures it, ``spend_app.services.storage_scan``) is above its quota, ``--apply``
records the current size, rounded up to a whole GB, as
``UserQuota.storage_grandfathered_gb`` until ``now + STORAGE_GRACE_DAYS``. During
the grace the account keeps working up to that size and sees a banner saying
so; afterwards the plan quota applies again, and an account still above it can
read, download and delete, but not grow. Output is counts only, never names.
"""

from __future__ import annotations

import math
from collections import Counter
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

GIB = 1024**3
BUCKETS = ((16, "<=16 GB"), (32, "16-32 GB"), (64, "32-64 GB"))


def bucket(used_bytes: int) -> str:
    for upper, label in BUCKETS:
        if used_bytes <= upper * GIB:
            return label
    return ">64 GB"


class Command(BaseCommand):
    help = "Record a storage grace for accounts above a lowered quota (counts only)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write the grace")
        parser.add_argument("--days", type=int, default=None, help="Grace length")

    def handle(self, *args, **options):
        from apps.infra.spend_app.services.per_user import run_per_user
        from apps.infra.spend_app.services.storage_scan import user_storage_bytes
        from apps.workspace.console_app.models import UserQuota
        from config.settings.quotas import STORAGE_GRACE_DAYS, get_user_quotas

        days = options["days"] if options["days"] is not None else STORAGE_GRACE_DAYS
        until = timezone.now() + timedelta(days=days)
        sizes = Counter()
        counts = Counter()

        def grandfather(user):
            used = user_storage_bytes(user)
            sizes[bucket(used)] += 1
            quota = get_user_quotas(user)["storage"]
            if quota.get("grace_until"):
                counts["already"] += 1
                return
            if used <= int(quota["total_gb"]) * GIB:
                return
            counts["over"] += 1
            if options["apply"]:
                row, _ = UserQuota.objects.get_or_create(user=user)
                row.storage_grandfathered_gb = math.ceil(used / GIB)
                row.storage_grace_until = until
                row.save(
                    update_fields=[
                        "storage_grandfathered_gb",
                        "storage_grace_until",
                        "updated_at",
                    ]
                )
                counts["granted"] += 1

        tally = run_per_user(
            get_user_model().objects.filter(is_active=True).iterator(),
            grandfather,
            loop="grandfather_storage",
            require_workspace_name=True,
        )
        self.stdout.write(f"size distribution: {dict(sorted(sizes.items()))}")
        self.stdout.write(f"over quota (no grace yet): {counts['over']}")
        self.stdout.write(f"already in grace: {counts['already']}")
        self.stdout.write(f"skipped: {dict(sorted(tally.skipped.items()))}")
        if options["apply"]:
            self.stdout.write(
                f"grace recorded until {until:%Y-%m-%d}: {counts['granted']}"
            )
        else:
            self.stdout.write("dry run: nothing written (use --apply)")
