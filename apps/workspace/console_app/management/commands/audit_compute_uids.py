"""List compute uids that the host gives to someone other than their hub user.

Usage:
    python manage.py audit_compute_uids                 # report only (read-only)
    python manage.py audit_compute_uids --json
    python manage.py audit_compute_uids --reissue       # fix: give each LIVE
                                                        # colliding user a fresh uid

A *live* collision is a signed-up user whose next job would run as a uid the
host gives to someone else: fix it before that user starts anything. A
*retired* collision is a row left by a deleted user; it only keeps the uid
reserved and needs no action. ``--reissue`` detaches each live row (its uid
stays reserved, never reused) and allocates a fresh host-free uid. It never
touches host accounts. Exit status 1 while any live collision remains.
"""

import json

from django.core.management.base import BaseCommand

from apps.workspace.console_app.models import ComputeIdentity
from apps.workspace.console_app.services.compute_identity import (
    find_collisions,
    retire_and_reissue,
)


class Command(BaseCommand):
    help = "Report (and optionally fix) compute uids that collide with host accounts"

    def add_arguments(self, parser):
        parser.add_argument(
            "--json", action="store_true", help="machine-readable output"
        )
        parser.add_argument(
            "--reissue",
            action="store_true",
            help="give every live colliding user a fresh uid (old uid stays reserved)",
        )

    def handle(self, *args, **options):
        collisions = find_collisions()
        fixed = []
        if options["reissue"]:
            for c in collisions:
                if not c.live:
                    continue
                row = ComputeIdentity.objects.get(uid=c.uid)
                new = retire_and_reissue(row)
                fixed.append(
                    {"username": c.username, "old_uid": c.uid, "new_uid": new.uid}
                )
            collisions = find_collisions()
        live = [c for c in collisions if c.live]
        report = {
            "identities": ComputeIdentity.objects.count(),
            "live_collisions": [c.__dict__ for c in live],
            "retired_collisions": [c.__dict__ for c in collisions if not c.live],
            "reissued": fixed,
        }
        if options["json"]:
            self.stdout.write(json.dumps(report, default=str))
        else:
            self.stdout.write(
                f"{report['identities']} compute identities; "
                f"{len(live)} live collision(s), "
                f"{len(report['retired_collisions'])} retired"
            )
            for c in collisions:
                kind = "LIVE" if c.live else "retired"
                self.stdout.write(f"  {kind:7} uid {c.uid} {c.username}: {c.reason}")
            for f in fixed:
                self.stdout.write(
                    f"  reissued {f['username']}: {f['old_uid']} -> {f['new_uid']}"
                )
        if live:
            raise SystemExit(1)
