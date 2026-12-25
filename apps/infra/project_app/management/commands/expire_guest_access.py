"""Remove expired guest (time-boxed) project memberships now."""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Remove expired guest project memberships and record the expiry."

    def handle(self, *args, **options):
        from apps.infra.project_app.services.guest_access import expire_due_access

        removed = expire_due_access()
        self.stdout.write(f"expired {removed} guest membership(s)")
