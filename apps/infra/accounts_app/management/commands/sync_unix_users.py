"""
Management command: sync_unix_users

Ensures the in-container Linux account and the hub-owned data directory of
every Django user, and reports directories the hub cannot use. It never changes
the ownership or mode of existing user data (see
``unix_user.ensure_user_data_dir``); repairing a mislabelled directory is a
host operation.

Usage:
    python manage.py sync_unix_users
    python manage.py sync_unix_users --dry-run
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.infra.accounts_app.services.unix_user import (
    ensure_linux_account,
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

    def handle(self, *args, **options):
        User = get_user_model()
        dry_run = options["dry_run"]
        accounts_only = options["accounts_only"]

        users = User.objects.select_related("auth_profile").order_by("pk")
        total = users.count()

        self.stdout.write(
            f"Syncing Unix accounts for {total} users"
            + (" [DRY RUN]" if dry_run else "")
        )

        created = 0
        dirs_usable = 0
        errors = 0

        for user in users:
            uid = get_unix_uid(user)

            if dry_run:
                action = (
                    "would ensure account"
                    if accounts_only
                    else "would ensure account + check data dir"
                )
                self.stdout.write(f"  {user.username}: UID={uid} ({action})")
                continue

            ok_account = ensure_linux_account(user)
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
                )

            if accounts_only:
                continue

            # Update UserProfile.unix_uid/unix_gid if not already set
            try:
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
