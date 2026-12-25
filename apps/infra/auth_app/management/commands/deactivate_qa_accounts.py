"""Deactivate release-check / QA throwaway accounts at the end of a run.

QA accounts live only on the reserved QA domain
(``auth_app.internal_accounts.QA_EMAIL_DOMAIN``, ``qa.scitex.invalid``); an
account on any other domain is never touched by this command.

    python manage.py deactivate_qa_accounts                     # every active QA account
    python manage.py deactivate_qa_accounts --username NAME     # only these (repeatable)
    python manage.py deactivate_qa_accounts --dry-run           # list, change nothing

Run it as the last step of every release check / QA walk, so no throwaway
account outlives its run (the lifecycle walk's cleanup does it already).
"""

from django.core.management.base import BaseCommand

from apps.infra.auth_app.internal_accounts import (
    QA_EMAIL_DOMAIN,
    deactivate_qa_accounts,
)


class Command(BaseCommand):
    help = f"Deactivate active QA accounts (addresses @{QA_EMAIL_DOMAIN} only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--username",
            action="append",
            default=None,
            help="Only this QA account (repeatable). Default: all of them.",
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="List them; change nothing."
        )

    def handle(self, *args, username=None, dry_run=False, **options):
        names = deactivate_qa_accounts(username, dry_run=dry_run)
        verb = "Would deactivate" if dry_run else "Deactivated"
        self.stdout.write(
            f"{verb} {len(names)} QA account(s)"
            + (": " + ", ".join(names) if names else ".")
        )
