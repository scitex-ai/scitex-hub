#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Internal accounts: accounts the hub runs itself, not researchers.

ONE rule decides it, used by every place that counts or mails "our users":

* an address on an INTERNAL DOMAIN (:data:`INTERNAL_EMAIL_DOMAINS`):

  - ``visitor.scitex.local``: the visitor pool (``visitor-001`` ... and
    ``readonly-visitor``), kept for the try-without-signup flow;
  - :data:`QA_EMAIL_DOMAIN` (``qa.scitex.invalid``): release-check / QA
    throwaway accounts. ``.invalid`` is reserved by RFC 2606 / RFC 6761, so no
    message to it can ever be delivered;

* or a staff / superuser account (the operator's admin account).

What follows from the rule:

* ``send_user_notice --all-active-users`` never mails an internal account
  (:func:`exclude_internal`);
* user counts on the status page leave them out (:func:`exclude_internal`,
  :func:`count_real_user_ids`);
* ``mail_delivery.deliver`` never hands a message for an internal domain to
  SMTP (:func:`is_internal_email`): those mailboxes do not exist, and a bounce
  only hurts the sender's reputation;
* QA tooling creates its accounts with :func:`qa_email` and deactivates them at
  the end of each run (``manage.py deactivate_qa_accounts``).

Extra domains can be added with the ``SCITEX_HUB_INTERNAL_EMAIL_DOMAINS``
setting (a list); the two above are always included.
"""

from __future__ import annotations

from email.utils import parseaddr
from typing import Iterable

from django.db.models import Q

#: The visitor pool's address domain.
VISITOR_EMAIL_DOMAIN = "visitor.scitex.local"
#: The ONLY domain release-check / QA throwaway accounts may use.
QA_EMAIL_DOMAIN = "qa.scitex.invalid"
#: Always internal, whatever the settings say.
INTERNAL_EMAIL_DOMAINS = (VISITOR_EMAIL_DOMAIN, QA_EMAIL_DOMAIN)
#: Names no mailbox can ever stand behind: RFC 2606 / RFC 6761 (reserved for
#: tests and documentation) and RFC 6762 (``.local``, the local network).
RESERVED_TOP_LEVEL = ("invalid", "test", "example", "localhost", "local")
RESERVED_DOMAINS = ("example.com", "example.net", "example.org")

__all__ = [
    "INTERNAL_EMAIL_DOMAINS",
    "QA_EMAIL_DOMAIN",
    "VISITOR_EMAIL_DOMAIN",
    "count_real_user_ids",
    "deactivate_qa_accounts",
    "exclude_internal",
    "internal_accounts_q",
    "internal_domains",
    "is_internal_account",
    "is_internal_email",
    "is_undeliverable_email",
    "qa_email",
]


def internal_domains() -> tuple[str, ...]:
    """The built-in internal domains plus ``SCITEX_HUB_INTERNAL_EMAIL_DOMAINS``."""
    from django.conf import settings

    extra = getattr(settings, "SCITEX_HUB_INTERNAL_EMAIL_DOMAINS", ()) or ()
    if isinstance(extra, str):
        extra = extra.split(",")
    domains = list(INTERNAL_EMAIL_DOMAINS)
    for domain in extra:
        domain = domain.strip().lower().lstrip("@")
        if domain and domain not in domains:
            domains.append(domain)
    return tuple(domains)


def is_internal_email(address: str | None) -> bool:
    """True when ``address`` is on an internal domain (case-insensitive)."""
    domain = (address or "").strip().rpartition("@")[2].lower()
    return bool(domain) and domain in internal_domains()


def is_undeliverable_email(address: str | None) -> bool:
    """True when no mailbox can exist at ``address``: internal or reserved.

    Wider than :func:`is_internal_email`, which says whose account it is. This
    one only says that a mail there could do nothing but bounce.
    """
    plain = parseaddr(address or "")[1]
    domain = plain.rpartition("@")[2].lower().rstrip(".")
    if not domain:
        return False
    return (
        is_internal_email(plain)
        or domain.rpartition(".")[2] in RESERVED_TOP_LEVEL
        or any(domain == r or domain.endswith("." + r) for r in RESERVED_DOMAINS)
    )


def is_internal_account(user) -> bool:
    """True for an internal account (see the module docstring for the rule)."""
    return bool(
        getattr(user, "is_staff", False)
        or getattr(user, "is_superuser", False)
        or is_internal_email(getattr(user, "email", ""))
    )


def internal_accounts_q() -> Q:
    """The rule as a query filter on the user model."""
    q = Q(is_staff=True) | Q(is_superuser=True)
    for domain in internal_domains():
        q |= Q(email__iendswith="@" + domain)
    return q


def exclude_internal(queryset):
    """``queryset`` (of users) without the internal accounts."""
    return queryset.exclude(internal_accounts_q())


def count_real_user_ids(user_ids: Iterable) -> int:
    """How many of ``user_ids`` (e.g. from live sessions) are real users."""
    from django.contrib.auth import get_user_model

    ids = {str(uid) for uid in user_ids if uid}
    if not ids:
        return 0
    users = get_user_model().objects.filter(pk__in=ids)
    return exclude_internal(users).count()


def qa_email(username: str) -> str:
    """The address a QA / release-check throwaway account must use."""
    name = (username or "").strip()
    if not name or "@" in name:
        raise ValueError(f"not a bare username: {username!r}")
    return f"{name}@{QA_EMAIL_DOMAIN}"


def deactivate_qa_accounts(
    usernames: Iterable[str] | None = None, *, dry_run: bool = False
) -> list[str]:
    """Deactivate the ACTIVE accounts on :data:`QA_EMAIL_DOMAIN`.

    With ``usernames``, only those (still only if on the QA domain: an account
    elsewhere is never touched, whatever name is passed). Returns the usernames
    deactivated (or, with ``dry_run``, that would be). Sign-in, sessions and API
    keys all stop working for an inactive account; nothing is deleted.
    """
    from django.contrib.auth import get_user_model

    users = get_user_model().objects.filter(
        is_active=True, email__iendswith="@" + QA_EMAIL_DOMAIN
    )
    if usernames is not None:
        users = users.filter(username__in=list(usernames))
    names = sorted(users.values_list("username", flat=True))
    if names and not dry_run:
        users.filter(username__in=names).update(is_active=False)
    return names


# EOF
