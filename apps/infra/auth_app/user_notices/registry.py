"""The official notices, and how each one is rendered.

Every notice renders through the same branded layout (navy header with the
SciTeX mark, white card, company footer) in both HTML and plain text. Each
value a notice states comes from its owner: the effective date from
``legal_v2.EFFECTIVE_DATE``, the contact address and company details from
settings, the links from the URL conf. Nothing is typed into the mail twice.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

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
class Notice:
    """One notice. ``context`` returns the values its templates state."""

    id: str
    subject: str
    template: str
    context: Callable[[], dict]


@dataclass(frozen=True)
class RenderedNotice:
    notice_id: str
    subject: str
    html: str
    text: str


def site_url() -> str:
    """The absolute base for every link and image (a mail has no base URL)."""
    return (getattr(settings, "SITE_URL", "") or "https://scitex.ai").rstrip("/")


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
        "company_name": getattr(settings, "COMPANY_NAME", ""),
        "company_name_en": "SciTeX Inc.",
        "company_address": getattr(settings, "COMPANY_ADDRESS", ""),
    }


def _terms_privacy_context() -> dict:
    from apps.infra.public_app import legal_v2

    base = site_url()
    return {
        "effective_iso": legal_v2.EFFECTIVE_DATE.isoformat(),
        "effective_ja": legal_v2.date_ja(legal_v2.EFFECTIVE_DATE),
        "effective_en": legal_v2.date_en(legal_v2.EFFECTIVE_DATE),
        "terms_url_ja": f"{base}{reverse('public_app:terms_upcoming')}?lang=ja",
        "terms_url_en": f"{base}{reverse('public_app:terms_upcoming')}?lang=en",
        "privacy_url_ja": f"{base}{reverse('public_app:privacy_upcoming')}?lang=ja",
        "privacy_url_en": f"{base}{reverse('public_app:privacy_upcoming')}?lang=en",
    }


#: Every notice that can be sent, by id. The id is the idempotency key: a
#: broadcast never mails the same address twice for the same id.
NOTICES: dict[str, Notice] = {
    notice.id: notice
    for notice in (
        Notice(
            id="terms-privacy-2026-12-30",
            subject=(
                "【SciTeX】利用規約・プライバシーポリシー改定のお知らせ"
                " / Updates to our Terms of Use and Privacy Policy"
            ),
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


def render_notice(notice_id: str, *, icon_src: str | None = None) -> RenderedNotice:
    """The notice's subject, HTML body and plain-text body.

    The HTML shows the brand mark from ``icon_src``: by default the inline
    attachment (``cid:``) that ``send.build_message`` adds; a preview file
    passes :func:`brand_mark_data_uri` instead.
    """
    notice = get_notice(notice_id)
    context = {
        **_layout_context(icon_src or f"cid:{BRAND_MARK_CID}"),
        **notice.context(),
        "subject": notice.subject,
    }
    return RenderedNotice(
        notice_id=notice.id,
        subject=notice.subject,
        html=render_to_string(f"{TEMPLATE_DIR}/{notice.template}.html", context),
        text=render_to_string(f"{TEMPLATE_DIR}/{notice.template}.txt", context),
    )
