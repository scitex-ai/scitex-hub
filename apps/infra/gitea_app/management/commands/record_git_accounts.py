"""Record once, for the people who are there already, which Git account is theirs.

    python manage.py record_git_accounts            says what it would record
    python manage.py record_git_accounts --apply    records it
    python manage.py record_git_accounts --apply --person 12=345
                                                    somebody decided: user 12, account 345

An account is recorded when it was made at the time of the person's sign-up or
after it: then the Hub made it for this person. An older one was somebody's before
and is left alone, as is an administrator of the Git server: both are listed with
the reason. ``--person`` is for a case that somebody has looked at, also for an
administrator. Later accounts are recorded when the Hub makes them.

Run it before the version that asks for the record is live: a person without one
can make no project and send nothing.

The list names ids, not people.
"""

from datetime import datetime, timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from apps.infra.gitea_app.api_client import GiteaClient
from apps.infra.gitea_app.models import GitAccount

#: The two are made one after the other; clocks and old imports may differ.
TOLERANCE = timedelta(hours=1)


class Command(BaseCommand):
    help = "Record which account of the Git server is whose, by its id"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument(
            "--person", action="append", default=[], metavar="USER=ACCOUNT"
        )

    def handle(self, *args, **options):
        accounts = GiteaClient().list_users_admin()
        if not accounts:
            raise CommandError("the Git server names no account: nothing was compared")
        by_name = {a["login"].lower(): a for a in accounts}
        decided = _decided(options["person"], {a["id"]: a for a in accounts})
        known = set(GitAccount.objects.values_list("user_id", flat=True))
        rows, left, notes = [], [], []
        for user in User.objects.exclude(pk__in=known).order_by("pk"):
            account = decided.get(user.pk) or by_name.get(user.username.lower())
            if account is None:
                continue
            why = "" if user.pk in decided else _why_not(user, account)
            if why:
                left.append((user.pk, account["id"], why))
            else:
                rows.append(
                    GitAccount(
                        user=user,
                        account_id=account["id"],
                        administrator_confirmed=account["is_admin"],
                    )
                )
                if (account.get("email") or "").lower() != (user.email or "").lower():
                    notes.append((user.pk, account["id"]))
        for user_id, account_id, why in left:
            self.stdout.write(
                f"NOT RECORDED user {user_id}, account {account_id}: {why}"
            )
        for user_id, account_id in notes:
            self.stdout.write(
                f"note: user {user_id}, account {account_id} have different addresses"
            )
        if options["apply"]:
            GitAccount.objects.bulk_create(rows)
        self.stdout.write(
            f"{'recorded' if options['apply'] else 'would record'} {len(rows)}, "
            f"not recorded {len(left)}, recorded before {len(known)}"
        )


def _why_not(user, account) -> str:
    """Why the account is not surely the one made for this person; empty if it is."""
    if account["is_admin"]:
        return "an administrator of the Git server"
    made = datetime.fromisoformat(account["created"].replace("Z", "+00:00"))
    if made < user.date_joined - TOLERANCE:
        return "it is older than the person's account"
    return ""


def _decided(pairs, by_id) -> dict:
    decided = {}
    for pair in pairs:
        try:
            user_id, account_id = (int(part) for part in pair.split("="))
            decided[user_id] = by_id[account_id]
        except (ValueError, KeyError):
            raise CommandError(
                f"--person {pair}: USER=ACCOUNT, two known ids"
            ) from None
    return decided


# EOF
