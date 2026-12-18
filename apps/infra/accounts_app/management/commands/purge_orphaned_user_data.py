"""Find and remove artifacts of users that no longer exist.

Before the account-deletion service (UX audit M11), deleting a user removed
only database rows. This command finds what was left behind:

* ``data/users/<name>/`` (and ``USER_DATA_ROOT``) directories with no user;
* ``MEDIA_ROOT/users/<id>/`` and ``MEDIA_ROOT/user_containers/<id>/``;
* Gitea accounts attributable to a deleted hub user (an AccountDeletion
  record or a leftover workspace directory of that name). Other Gitea
  accounts without a hub user (admins, service/agent accounts) are only
  counted, never removed;
* Clew store tenant logins with no tenant row (when provisioning is set up).

``--dry-run`` prints counts and sizes only, never names. Without it, every
removal is recorded as an operator AccountDeletion.

Usage:
    python manage.py purge_orphaned_user_data --dry-run
    python manage.py purge_orphaned_user_data --skip-gitea
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.infra.accounts_app.services.account_deletion import (
    AccountDeletionIncomplete,
    AccountDeletionRefused,
    find_orphans,
    orphan_counts,
    purge_orphan,
)


class Command(BaseCommand):
    help = "Find (and with no --dry-run, remove) artifacts of deleted users"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print counts only; change nothing",
        )
        parser.add_argument(
            "--skip-gitea",
            action="store_true",
            help="Do not contact Gitea (no Gitea counts or removals)",
        )

    def handle(self, *args, dry_run, skip_gitea, **options):
        kwargs = {"gitea_client_factory": None} if skip_gitea else {}
        orphans = find_orphans(**kwargs)
        for key, value in orphan_counts(orphans).items():
            self.stdout.write(f"{key}: {value}")
        if orphans["errors"] and not dry_run:
            raise CommandError(
                "Could not list every source (" + ", ".join(orphans["errors"]) + "); "
                "fix that first so a partial view is not mistaken for the whole"
            )
        if dry_run:
            return

        gitea = {login.lower(): login for login in orphans["gitea"]}
        failures = 0
        jobs = []
        for name, paths in orphans["user_dirs"].items():
            jobs.append(
                {
                    "username": name,
                    "paths": paths,
                    "gitea_login": gitea.pop(name.lower(), ""),
                }
            )
        for login in gitea.values():
            jobs.append({"gitea_login": login})
        for user_id, paths in orphans["id_dirs"].items():
            jobs.append({"user_id": int(user_id), "paths": paths})
        for tenant_id in orphans["store_tenants"]:
            jobs.append({"tenant_id": tenant_id})
        for job in jobs:
            try:
                purge_orphan(**job)
            except (AccountDeletionIncomplete, AccountDeletionRefused) as exc:
                failures += 1
                self.stderr.write(str(exc))
        if failures:
            raise CommandError(f"{failures} of {len(jobs)} orphan removals failed")
        self.stdout.write(self.style.SUCCESS(f"{len(jobs)} orphan removals completed"))
