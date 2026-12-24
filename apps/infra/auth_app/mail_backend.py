#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The one place every Django mail of the Hub goes through.

``EMAIL_BACKEND`` is this class on every deployment; the backend that really
delivers (``SCITEX_HUB_EMAIL_BACKEND``, normally SMTP) stands behind it as
``settings.EMAIL_BACKEND_BEHIND``. Two things happen here, so that no sender has
to remember them:

* A recipient that can never have a mailbox (``example.com``, ``.invalid``, the
  Hub's internal domains: ``internal_accounts.is_undeliverable_email``) is taken
  out. Each such mail bounces, and bounces are what makes the large providers
  put the sender's other mails into the spam folder. The real recipients of the
  same message still get it.
* ``Message-ID`` names the sender's domain. Django writes the container's
  hostname there, which looks like a forged sender to a filter.

A message that had only such recipients counts as handled: nobody can receive
it, and trying again would change nothing.
"""

from __future__ import annotations

import copy
import logging
from email.utils import make_msgid, parseaddr

from django.conf import settings
from django.core.mail import get_connection
from django.core.mail.backends.base import BaseEmailBackend

from .internal_accounts import is_undeliverable_email

logger = logging.getLogger(__name__)

#: What ``EMAIL_BACKEND`` holds when this class is in use.
PATH = "apps.infra.auth_app.mail_backend.EmailBackend"
_LISTS = ("to", "cc", "bcc")


def holds_back(address: str | None) -> bool:
    """Whether a mail to ``address`` would be taken out here (not sent)."""
    return settings.EMAIL_BACKEND == PATH and is_undeliverable_email(address)


def _reachable(message):
    """``message`` for its reachable recipients, or ``None`` if there are none."""
    kept = {
        name: [a for a in getattr(message, name) or [] if not is_undeliverable_email(a)]
        for name in _LISTS
    }
    taken = [a for a in message.recipients() if is_undeliverable_email(a)]
    if taken:
        domains = sorted({parseaddr(a)[1].rpartition("@")[2].lower() for a in taken})
        logger.info(
            "Mail not sent to %d recipient(s) on %s: no mailbox can exist there",
            len(taken),
            ", ".join(domains),
        )
        if not any(kept.values()):
            return None
    copied = copy.copy(message)
    for name in _LISTS:
        setattr(copied, name, kept[name])
    return copied


def _with_message_id(message):
    headers = dict(message.extra_headers or {})
    sender = parseaddr(str(message.from_email or ""))[1].rpartition("@")[2]
    if sender and "message-id" not in {name.lower() for name in headers}:
        headers["Message-ID"] = make_msgid(domain=sender)
        message.extra_headers = headers
    return message


class EmailBackend(BaseEmailBackend):
    """See the module text."""

    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        self.behind = get_connection(
            settings.EMAIL_BACKEND_BEHIND, fail_silently=fail_silently, **kwargs
        )

    def open(self):
        return self.behind.open()

    def close(self):
        return self.behind.close()

    def send_messages(self, email_messages):
        messages = [m for m in email_messages or [] if m.recipients()]
        sendable = [m for m in map(_reachable, messages) if m is not None]
        held = len(messages) - len(sendable)
        if not sendable:
            return held
        sent = self.behind.send_messages([_with_message_id(m) for m in sendable])
        return held + (sent or 0)


# EOF
