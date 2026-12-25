"""The official notices, and how each one is rendered.

Every notice renders through the same branded layout (navy header with the
SciTeX mark, white card, company footer) in both HTML and plain text. Each
value a notice states comes from its owner: the effective date from
``legal_v2.EFFECTIVE_DATE``, the contact address and company details from
settings, the links from the URL conf. Nothing is typed into the mail twice.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from django.conf import settings
from django.template.loader import render_to_string
from django.urls import reverse

from config import branding

#: Templates live under this directory; ``<template>.html`` and ``<template>.txt``.
TEMPLATE_DIR = "auth_app/emails/notice"

#: Content-ID of the brand mark attached inside every notice (multipart/related).
#: Inline, not a remote URL: many clients block remote images by default, and a
#: gated host (dev behind Cloudflare Access) would show a broken image.
BRAND_MARK_CID = "scitex-mark@scitex.ai"


@dataclass(frozen=True)
class Audience:
    """Who gets a notice that is not for everyone: a rule, never a list.

    ``accounts`` returns the user query; ``gets`` keeps or drops one account where
    a query cannot say it. Both leave ``is_active`` alone: accounts that are
    switched off get no mail and are counted apart (``send.BroadcastReport``),
    unless ``switched_off`` says that the audience is those and only those.
    """

    #: Ends the footer's "This is an official notice to ...".
    addressed_to: str
    accounts: Callable[[], object]
    gets: Callable[[object], bool] = lambda user: True
    switched_off: bool = False


@dataclass(frozen=True)
class Notice:
    """One notice. ``context`` returns the values its templates state.

    Without an ``audience`` it is for every active account. ``person`` returns the
    values that differ from one account to the next; ``sample`` stands for them in
    the review copy and the preview files, so that these show nobody's data.

    ``groups`` are further audiences of the same notice. None of them is mailed with
    the first: each has to be named, confirmed and counted by itself. The record is
    one per notice and address, so nobody gets the notice in two groups.
    """

    id: str
    subject: str
    template: str
    context: Callable[[], dict]
    audience: Audience | None = None
    person: Callable[[object], dict] | None = None
    sample: dict = field(default_factory=dict)
    groups: dict[str, Audience] = field(default_factory=dict)

    def audience_of(self, group: str | None) -> Audience | None:
        return self.groups[group] if group else self.audience


@dataclass(frozen=True)
class RenderedNotice:
    notice_id: str
    subject: str
    html: str
    text: str


def site_url() -> str:
    """The absolute base for every link and image (a mail has no base URL)."""
    return (getattr(settings, "SITE_URL", "") or "https://scitex.ai").rstrip("/")


def page_url(username: str) -> str:
    """The absolute address of an account's own page."""
    return f"{site_url()}/{quote(username)}/"


def contact_email() -> str:
    return getattr(settings, "COMPANY_CONTACT_EMAIL", "") or branding.CONTACT_EMAIL


def brand_mark_path() -> Path:
    """The PNG brand mark (``branding.EMAIL_HEADER_ICON``) on disk."""
    from django.contrib.staticfiles import finders

    found = finders.find(branding.EMAIL_HEADER_ICON)
    if not found:
        raise FileNotFoundError(f"brand mark not found: {branding.EMAIL_HEADER_ICON}")
    return Path(found)


def brand_mark_data_uri() -> str:
    """The brand mark as a ``data:`` URI, for self-contained preview files."""
    data = base64.b64encode(brand_mark_path().read_bytes()).decode("ascii")
    return f"data:image/png;base64,{data}"


def _layout_context(icon_src: str) -> dict:
    base = site_url()
    return {
        "site_url": base,
        "icon_src": icon_src,
        "contact_email": contact_email(),
        "company_name_en": "SciTeX Inc.",
    }


def _terms_privacy_context() -> dict:
    from apps.infra.public_app import legal_v2

    base = site_url()
    # English only (operator 2026-12-16): the pages open in English, the
    # governing text; their language switch offers the Japanese translation.
    return {
        "effective_iso": legal_v2.EFFECTIVE_DATE.isoformat(),
        "effective_en": legal_v2.date_en(legal_v2.EFFECTIVE_DATE),
        "terms_url": f"{base}{reverse('public_app:terms_upcoming')}",
        "privacy_url": f"{base}{reverse('public_app:privacy_upcoming')}",
    }


#: Every notice that can be sent, by id. The id is the idempotency key: a
#: broadcast never mails the same address twice for the same id.
NOTICES: dict[str, Notice] = {
    notice.id: notice
    for notice in (
        Notice(
            id="terms-privacy-2026-12-30",
            subject="SciTeX: Updates to our Terms of Use and Privacy Policy",
            template="terms_privacy_2026_12_30",
            context=_terms_privacy_context,
        ),
    )
}


def get_notice(notice_id: str) -> Notice:
    try:
        return NOTICES[notice_id]
    except KeyError:
        known = ", ".join(sorted(NOTICES)) or "(none)"
        raise KeyError(f"unknown notice {notice_id!r}; known: {known}") from None


def render_notice(
    notice_id: str, *, icon_src: str | None = None, user=None
) -> RenderedNotice:
    """The notice's subject, HTML body and plain-text body.

    With ``user``, as that account gets it; without, with the notice's sample
    values where it differs from one account to the next.

    The HTML shows the brand mark from ``icon_src``: by default the inline
    attachment (``cid:``) that ``send.build_message`` adds; a preview file
    passes :func:`brand_mark_data_uri` instead.
    """
    notice = get_notice(notice_id)
    context = {
        **_layout_context(icon_src or f"cid:{BRAND_MARK_CID}"),
        **notice.context(),
        **(notice.person(user) if user is not None and notice.person else notice.sample),
        "addressed_to": (
            notice.audience.addressed_to
            if notice.audience
            else "everyone with a SciTeX account"
        ),
        "subject": notice.subject,
    }
    return RenderedNotice(
        notice_id=notice.id,
        subject=notice.subject,
        html=render_to_string(f"{TEMPLATE_DIR}/{notice.template}.html", context),
        text=render_to_string(f"{TEMPLATE_DIR}/{notice.template}.txt", context),
    )
