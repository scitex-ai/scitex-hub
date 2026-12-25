# -*- coding: utf-8 -*-
# File: apps/infra/auth_app/management/commands/send_user_notice.py
"""Send an official notice (auth_app/user_notices) to users.

    python manage.py send_user_notice --list
    python manage.py send_user_notice NOTICE --render-to DIR          # write .html/.txt, send nothing
    python manage.py send_user_notice NOTICE --to ADDR                 # ONE review copy
    python manage.py send_user_notice NOTICE --all-active-users        # dry run: count only
    python manage.py send_user_notice NOTICE --all-active-users --send --confirm NOTICE \\
        [--throttle-seconds 2] [--limit N] [--expect N]
    python manage.py send_user_notice NOTICE --its-audience            # a notice for some: count only
    python manage.py send_user_notice NOTICE --its-audience --send --confirm NOTICE --expect N

The broadcast is a dry run unless both ``--send`` and ``--confirm NOTICE`` (the
notice id typed again) are given. It is idempotent per notice id: an address
already sent this notice is skipped, so an interrupted or ``--limit``-ed run is
simply run again. ``--to`` review copies never mark anyone as notified.
A notice for some accounts names them by a rule in code (``registry.Audience``); it
can only be sent with ``--its-audience``, and only with ``--expect`` and the number that
was approved: with any other number nothing is sent. Further groups of a notice are left
out until they are named: ``--group NAME``, confirmed as ``--confirm NOTICE:NAME``, with
their own ``--expect``. Nobody gets one notice twice, whatever the group. The output holds counts, never a
name or an address. After three failed sends in a row the run ends.
Internal accounts (``auth_app.internal_accounts``: the visitor pool, QA
throwaways on the reserved QA domain, staff) are never broadcast recipients.
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.infra.auth_app.user_notices.registry import (
    NOTICES,
    brand_mark_data_uri,
    render_notice,
)
from apps.infra.auth_app.user_notices.send import (
    DEFAULT_THROTTLE_SECONDS,
    UnexpectedCount,
    broadcast,
    send_demo,
)


class Command(BaseCommand):
    help = (
        "Send an official notice: one review copy (--to) or, with --send and "
        "--confirm, to all active users (idempotent, throttled; dry run otherwise)."
    )

    def add_arguments(self, parser):
        parser.add_argument("notice_id", nargs="?", help="Notice id (see --list).")
        parser.add_argument("--list", action="store_true", help="List the notices.")
        target = parser.add_mutually_exclusive_group()
        target.add_argument("--to", default="", help="Send ONE review copy here.")
        target.add_argument(
            "--all-active-users",
            action="store_true",
            help=(
                "Every active account except internal ones (visitor pool, QA, "
                "staff); dry run unless --send --confirm."
            ),
        )
        target.add_argument(
            "--its-audience",
            action="store_true",
            help=(
                "The accounts this notice names by its rule; dry run unless "
                "--send --confirm --expect."
            ),
        )
        target.add_argument(
            "--render-to",
            default="",
            help="Write <notice>.html and <notice>.txt into this directory.",
        )
        parser.add_argument(
            "--send", action="store_true", help="Really send the broadcast."
        )
        parser.add_argument(
            "--confirm",
            default="",
            help="The notice id again; required with --send.",
        )
        parser.add_argument(
            "--throttle-seconds",
            type=float,
            default=DEFAULT_THROTTLE_SECONDS,
            help=f"Wait between sends (default {DEFAULT_THROTTLE_SECONDS}).",
        )
        parser.add_argument(
            "--limit", type=int, default=None, help="At most N sends this run."
        )

        parser.add_argument(
            "--group",
            default="",
            help="With --its-audience: another group of the notice, by its name.",
        )
        parser.add_argument(
            "--expect",
            type=int,
            default=None,
            help="The approved number of recipients; nothing is sent when it differs.",
        )

    def handle(self, *args, **options):
        if options["list"]:
            for notice in NOTICES.values():
                self.stdout.write(f"{notice.id}\t{notice.subject}")
            return
        notice_id = options["notice_id"]
        if not notice_id:
            raise CommandError("Give a notice id (see --list).")
        if notice_id not in NOTICES:
            raise CommandError(
                f"Unknown notice {notice_id!r}. Known: {', '.join(sorted(NOTICES))}"
            )

        if options["render_to"]:
            self._render_to(notice_id, Path(options["render_to"]))
            return
        if options["to"]:
            self._demo(notice_id, options["to"])
            return
        for_some = NOTICES[notice_id].audience is not None
        if options["all_active_users"] and for_some:
            raise CommandError(f"{notice_id} is not for everyone: use --its-audience.")
        if options["its_audience"] and not for_some:
            raise CommandError(f"{notice_id} names no audience: use --all-active-users.")
        group = options["group"]
        if group and (not options["its_audience"] or group not in NOTICES[notice_id].groups):
            known = ", ".join(sorted(NOTICES[notice_id].groups)) or "(none)"
            raise CommandError(f"--group goes with --its-audience. Known: {known}")
        if options["all_active_users"] or options["its_audience"]:
            self._broadcast(notice_id, options)
            return
        raise CommandError(
            "Choose one of --to, --all-active-users, --its-audience or --render-to."
        )

    def _render_to(self, notice_id, directory: Path):
        rendered = render_notice(notice_id, icon_src=brand_mark_data_uri())
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{notice_id}.html").write_text(rendered.html, encoding="utf-8")
        (directory / f"{notice_id}.txt").write_text(
            f"Subject: {rendered.subject}\n\n{rendered.text}", encoding="utf-8"
        )
        self.stdout.write(f"Wrote {notice_id}.html and {notice_id}.txt to {directory}")

    def _demo(self, notice_id, to):
        try:
            result = send_demo(notice_id, to)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        domain = to.rpartition("@")[2]
        if not result.ok:
            raise CommandError(
                f"Review copy of {notice_id} to a {domain} address NOT sent: "
                f"{result.reason}"
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Review copy of {notice_id} sent to {to} (tries: {result.tries})"
            )
        )

    def _broadcast(self, notice_id, options):
        really = options["send"]
        typed = f"{notice_id}:{options['group']}" if options["group"] else notice_id
        if really and options["confirm"] != typed:
            raise CommandError(
                "--send needs --confirm with the notice id typed again "
                f"(--confirm {typed})."
            )
        if really and options["its_audience"] and options["expect"] is None:
            raise CommandError("--send to an audience needs --expect with the approved number.")
        if options["throttle_seconds"] < 0:
            raise CommandError("--throttle-seconds must be >= 0.")
        try:
            report = broadcast(
                notice_id,
                dry_run=not really,
                throttle_seconds=options["throttle_seconds"],
                limit=options["limit"],
                expect=options["expect"],
                group=options["group"] or None,
                progress=self.stdout.write,
            )
        except UnexpectedCount as exc:
            raise CommandError(str(exc)) from exc
        prefix = "" if really else "DRY RUN (nothing sent): "
        self.stdout.write(prefix + report.summary())
        if report.failed:
            raise CommandError(
                f"{report.failed} send(s) failed: {report.failed_reasons}. "
                "Run again to retry them."
            )
