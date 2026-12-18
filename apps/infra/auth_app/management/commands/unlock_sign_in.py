"""Lift a sign-in lockout (auth_app.login_throttle) before its window ends.

The recovery path for an operator whose own account (or office address) was
locked, by their own mistypes or by someone else's attempts. ``--account``
lifts every lock on the account, from any address:

    python manage.py unlock_sign_in --account scitex-admin
    python manage.py unlock_sign_in --account scitex-admin --ip 203.0.113.7
    python manage.py unlock_sign_in --ip 203.0.113.7
"""

from django.core.management.base import BaseCommand, CommandError

from apps.infra.auth_app.login_throttle import unlock


class Command(BaseCommand):
    help = "Clear failed sign-in counters for an account and/or a client address."

    def add_arguments(self, parser):
        parser.add_argument("--account", help="Username or e-mail address.")
        parser.add_argument("--ip", help="Client IP address.")

    def handle(self, *args, account=None, ip=None, **options):
        if not account and not ip:
            raise CommandError("Give --account, --ip, or both.")
        cleared = unlock(identity=account, ip=ip)
        self.stdout.write(f"Cleared {cleared} sign-in counter(s).")
