#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Can the domain of a typed address receive mail, and was another one meant?

For the sign-up form: a person who mistypes the address waits for a code that
never comes. Nothing here says anything about accounts, only about the domain.
"""

from __future__ import annotations

import hashlib
import time

from django.conf import settings
from django.core.cache import cache
from django.utils.translation import gettext as _

from .internal_accounts import is_internal_email, is_undeliverable_email

#: Longest wait for all DNS questions about one address, in seconds.
LOOKUP_SECONDS = 2.0
_KEEP_YES, _KEEP_NO = 24 * 3600, 10 * 60

#: The large providers a near miss is compared with.
PROVIDERS = (
    "gmail.com",
    "googlemail.com",
    "yahoo.co.jp",
    "yahoo.com",
    "outlook.com",
    "outlook.jp",
    "hotmail.com",
    "hotmail.co.jp",
    "icloud.com",
    "docomo.ne.jp",
    "ezweb.ne.jp",
    "softbank.ne.jp",
)
#: Real mail providers that look like a slip of one above.
_REAL = {"mail.com", "ymail.com", "email.com", "gmx.com"}
#: Slips further away than one letter.
_SLIPS = {
    "gmail.jp": "gmail.com",
    "gmail.co.jp": "gmail.com",
    "gmail.ne.jp": "gmail.com",
    "yahoo.jp": "yahoo.co.jp",
    "yahoo.ne.jp": "yahoo.co.jp",
    "yahoo.com.jp": "yahoo.co.jp",
    "outlook.co.jp": "outlook.jp",
}


def _one_slip(typed: str, meant: str) -> bool:
    """One letter missing, too many, wrong, or two neighbours exchanged."""
    start = 0
    while start < min(len(typed), len(meant)) and typed[start] == meant[start]:
        start += 1
    a, b = typed[start:], meant[start:]
    exchanged = a[:2] == b[:2][::-1] and a[2:] == b[2:]
    return a != b and (a[1:] == b or a == b[1:] or a[1:] == b[1:] or exchanged)


def suggestion_for(email: str) -> str:
    """The address that was probably meant, or ``""``."""
    name, _at, domain = (email or "").strip().rpartition("@")
    domain = domain.lower()
    if not name or not domain or domain in _REAL or domain in PROVIDERS:
        return ""
    meant = _SLIPS.get(domain) or next(
        (known for known in PROVIDERS if _one_slip(domain, known)), ""
    )
    return f"{name}@{meant}" if meant else ""


def ask_dns(domain: str) -> bool | None:
    """True / False when DNS says so, ``None`` when it does not answer in time."""
    try:
        import dns.exception
        import dns.resolver
    except ImportError:
        return None
    until = time.monotonic() + LOOKUP_SECONDS
    for kind in ("MX", "A", "AAAA"):
        left = until - time.monotonic()
        if left <= 0:
            return None
        try:
            answer = dns.resolver.resolve(domain, kind, lifetime=left)
        except dns.resolver.NXDOMAIN:
            return False
        except dns.resolver.NoAnswer:
            continue
        except (dns.exception.DNSException, OSError, UnicodeError):
            return None
        if kind != "MX":
            return True
        # RFC 7505: "." as the only server means "this domain takes no mail".
        return any(str(record.exchange) != "." for record in answer)
    return False


def receives_mail(domain: str, ask=ask_dns) -> bool | None:
    """Whether ``domain`` has a mail server; ``None`` when nobody can tell now."""
    key = "mail_domain:" + hashlib.sha256(domain.encode()).hexdigest()[:32]
    known = cache.get(key)
    if known is None:
        known = ask(domain)
        if known is not None:
            cache.set(key, known, _KEEP_YES if known else _KEEP_NO)
    return known


def problem_with(email: str, ask=ask_dns) -> str:
    """Why no code can reach ``email``, in the reader's language, or ``""``.

    The accounts of our own release checks (``is_internal_email``) sign up
    through the same form; their mail is never sent (:mod:`.mail_backend`).
    """
    if not settings.SIGNUP_MAIL_DOMAIN_CHECK or is_internal_email(email):
        return ""
    domain = email.rpartition("@")[2].lower()
    if is_undeliverable_email(email):
        return _(
            "No mail can reach %(domain)s. Please enter an address you can read."
        ) % {"domain": domain}
    if receives_mail(domain, ask) is not False:
        return ""
    meant = suggestion_for(email)
    if meant:
        return _("%(domain)s receives no mail. Did you mean %(address)s?") % {
            "domain": domain,
            "address": meant,
        }
    return _("%(domain)s receives no mail. Please check the address.") % {
        "domain": domain
    }


# EOF
