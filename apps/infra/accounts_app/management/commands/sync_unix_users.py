"""
Management command: sync_unix_users

Ensures the in-container Linux account and the hub-owned data directory of
every Django user, and reports directories the hub cannot use. It never changes
the ownership or mode of existing user data (see
``unix_user.ensure_user_data_dir``); repairing a mislabelled directory is a
host operation.

The accounts are made in one go: the development start waits for this command.

Usage:
    python manage.py sync_unix_users
    python manage.py sync_unix_users --dry-run
"""

from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.infra.accounts_app.services.unix_accounts import ETC
from apps.infra.accounts_app.services.unix_user import (
    ensure_linux_accounts,
    ensure_user_data_dir,
    get_unix_uid,
)


class Command(BaseCommand):
    help = "Ensure Linux accounts and hub-usable data dirs for all Django users"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be done without making any changes",
        )
        parser.add_argument(
            "--accounts-only",
            action="store_true",
            help="Restore container accounts without touching data dirs or profile records",
        )

        parser.add_argument(
            "--etc",
            type=Path,
            default=ETC,
            help="Folder of passwd, shadow, group and gshadow (default: /etc)",
        )

    def _accounts(self, users, etc) -> dict:
        """``{user.pk: reason}`` of those without an account; never stops a start."""
        try:
            return ensure_linux_accounts(users, etc)
        except OSError as exc:
            self.stderr.write(f"  WARN: no account could be made: {exc}")
            return {user.pk: str(exc) for user in users}

    def handle(self, *args, **options):
        User = get_user_model()
        dry_run = options["dry_run"]
        accounts_only = options["accounts_only"]

        users = User.objects.select_related("profile").order_by("pk")
        total = users.count()

        self.stdout.write(
            f"Syncing Unix accounts for {total} users"
            + (" [DRY RUN]" if dry_run else "")
        )

        without_account = {} if dry_run else self._accounts(users, options["etc"])

        created = 0
        dirs_usable = 0
        errors = 0

        for user in users:
            if dry_run:
                uid = get_unix_uid(user)
                action = (
                    "would ensure account"
                    if accounts_only
                    else "would ensure account + check data dir"
                )
                self.stdout.write(f"  {user.username}: UID={uid} ({action})")
                continue

            reason = without_account.get(user.pk, "")
            ok_account = not reason
            if ok_account:
                created += 1

            ok_data_dir = True if accounts_only else ensure_user_data_dir(user)
            if ok_data_dir and not accounts_only:
                dirs_usable += 1

            if not ok_account or not ok_data_dir:
                errors += 1
                self.stderr.write(
                    f"  WARN: partial failure for {user.username} "
                    f"(account={ok_account}, data_dir={ok_data_dir})"
                    + (f": {reason}" if reason else "")
                )

            if accounts_only:
                continue

            # Update UserProfile.unix_uid/unix_gid if not already set
            try:
                uid = get_unix_uid(user)
                profile = user.profile
                if profile.unix_uid != uid:
                    profile.unix_uid = uid
                    profile.unix_gid = uid
                    profile.save(update_fields=["unix_uid", "unix_gid"])
            except Exception as exc:
                self.stderr.write(
                    f"  WARN: could not update profile for {user.username}: {exc}"
                )

        if not dry_run:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Done: {created} accounts ensured, "
                    f"{dirs_usable} data dirs usable, "
                    f"{errors} errors"
                )
            )
