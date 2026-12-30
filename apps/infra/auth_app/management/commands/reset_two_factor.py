"""Remove an account's two-factor authenticators (operator recovery).

Removes the TOTP app, the recovery codes and every passkey, so a lost phone
cannot sign in any more.

For a staff member who lost both the authenticator device and the recovery
codes when no other superuser can do it in the admin (prod may have exactly
one). Needs shell access to the server, which is itself the stronger factor:

    python manage.py reset_two_factor <username> --yes

The account keeps its password; at its next sign-in a staff account is sent
to TOTP enrolment again.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Delete a user's TOTP app, recovery codes and passkeys (lost device)."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument(
            "--yes", action="store_true", help="Confirm the reset (required)."
        )

    def handle(self, *args, username, yes=False, **options):
        from allauth.mfa.models import Authenticator

        user = get_user_model().objects.filter(username=username).first()
        if user is None:
            raise CommandError(f"No account named {username!r}.")
        if not yes:
            raise CommandError("Add --yes to remove this account's authenticators.")
        deleted, _ = Authenticator.objects.filter(user=user).delete()
        self.stdout.write(f"Removed {deleted} authenticator(s) for {username}.")

