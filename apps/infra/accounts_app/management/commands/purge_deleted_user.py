"""Finish account deletions that failed part-way (retry path of M11).

Every account deletion leaves an ``AccountDeletion`` audit record. When a step
failed (Gitea down, store unreachable, a file that could not be removed) the
record is ``failed`` and the account stays deactivated with its username
reserved. This command re-runs the unfinished steps; already-removed artifacts
are recorded as ``absent``, so running it twice is safe.

Usage:
    python manage.py purge_deleted_user --all-failed
    python manage.py purge_deleted_user <username> [<username> ...]
    python manage.py purge_deleted_user --all-failed --dry-run
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.infra.accounts_app.models import AccountDeletion
from apps.infra.accounts_app.services.account_deletion import (
    AccountDeletionIncomplete,
    AccountDeletionRefused,
    retry_account_deletion,
)


class Command(BaseCommand):
    help = "Retry account deletions whose artifacts were not all removed"

    def add_arguments(self, parser):
        parser.add_argument("usernames", nargs="*", help="Usernames to retry")
        parser.add_argument(
            "--all-failed",
            action="store_true",
            help="Retry every deletion that is not completed",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print how many deletions would be retried; change nothing",
        )

    def handle(self, *args, usernames, all_failed, dry_run, **options):
        if not usernames and not all_failed:
            raise CommandError("Give usernames or --all-failed")
        records = AccountDeletion.objects.exclude(
            status=AccountDeletion.Status.COMPLETED
        )
        if usernames:
            records = records.filter(username__in=usernames)
        records = list(records.order_by("created_at"))
        if dry_run:
            self.stdout.write(f"unfinished deletions: {len(records)}")
            return
        failed = 0
        for record in records:
            try:
                retry_account_deletion(record)
            except (AccountDeletionIncomplete, AccountDeletionRefused) as exc:
                failed += 1
                self.stderr.write(f"#{record.pk}: {exc}")
            else:
                self.stdout.write(f"#{record.pk}: completed")
        if failed:
            raise CommandError(f"{failed} of {len(records)} deletions still incomplete")
        self.stdout.write(self.style.SUCCESS(f"{len(records)} deletions completed"))
