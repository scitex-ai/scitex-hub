"""Prove the error rail end to end on a running deployment.

    python manage.py errors_selftest

Logs one ERROR (with an exception) through the configured ``scitex.errors``
logger -- the same path production failures take -- carrying planted,
test-only secret-shaped values. It then waits for the writer and reports:

* the stored group (id, count, status) and its staff URL;
* whether any planted value reached the database (it must not);
* whether a mail went out (new group, ERRORS_NOTIFY_ENABLED) or was gated.

The planted values are generated per run and are not credentials. Each run
uses a fresh marker, so it creates a new group named "errors_selftest ...";
resolve or ignore it on the staff page afterwards. Exit status 1 if nothing
was stored or a planted value leaked.
"""

from __future__ import annotations

import logging
import secrets

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class ErrorsSelftestFailure(RuntimeError):
    """The exception the self-test raises and logs."""


def _store_handlers(logger: logging.Logger) -> list:
    """The enabled ErrorStoreHandlers a record on ``logger`` reaches."""
    from apps.infra.errors_app.handler import ErrorStoreHandler

    found = []
    current: logging.Logger | None = logger
    while current is not None:
        found += [
            h
            for h in current.handlers
            if isinstance(h, ErrorStoreHandler) and h._is_enabled()
        ]
        current = current.parent if current.propagate else None
    return found


class Command(BaseCommand):
    help = "Log one test ERROR through the error rail and verify it was stored, scrubbed and notified."

    def handle(self, *args, **options):
        from apps.infra.errors_app import notify
        from apps.infra.errors_app.models import ErrorEvent, ErrorGroup

        logger = logging.getLogger("scitex.errors")
        handlers = _store_handlers(logger)
        if not handlers:
            raise CommandError(
                "No enabled error_store handler on 'scitex.errors' (check LOGGING "
                "and ERRORS_STORE_ENABLED)."
            )
        marker = secrets.token_hex(4)
        planted = {
            "password": "selftest-pw-" + secrets.token_hex(6),
            "token": "selftest-tok-" + secrets.token_hex(6),
            "dsn": "selftest-dsn-" + secrets.token_hex(6),
        }
        try:
            raise ErrorsSelftestFailure(
                f"errors_selftest {marker}: password={planted['password']} "
                f"postgres://hub:{planted['dsn']}@db/hub "
                f"Authorization: Bearer {planted['token']}"
            )
        except ErrorsSelftestFailure:
            logger.exception("errors_selftest %s token=%s", marker, planted["token"])
        for handler in handlers:
            handler.flush()

        group = ErrorGroup.objects.filter(
            title__contains=f"errors_selftest {marker}"
        ).first()
        if group is None:
            raise CommandError(
                "No group was stored. Is the 'error_store' handler attached to "
                "'scitex.errors' in LOGGING, and is the database reachable?"
            )
        stored = [
            str(v)
            for v in ErrorGroup.objects.filter(pk=group.pk).values().first().values()
        ]
        for row in ErrorEvent.objects.filter(group=group).values():
            stored.extend(str(v) for v in row.values())
        text = "\n".join(stored)
        leaked = [name for name, value in planted.items() if value in text]

        self.stdout.write(
            f"group      {group.pk} count={group.count} status={group.status}"
        )
        self.stdout.write(f"url        {notify.group_url(group)}")
        self.stdout.write(
            f"scrubbed   {'NO, leaked: ' + ', '.join(leaked) if leaked else 'yes (0 planted values stored)'}"
        )
        self.stdout.write(
            f"mail       {'enabled -> ' + ', '.join(notify.recipients()) if notify.enabled() else 'gated (ERRORS_NOTIFY_ENABLED off; DEBUG=' + str(settings.DEBUG) + ')'}"
        )
        if leaked:
            raise CommandError("planted secret values reached the error store")
