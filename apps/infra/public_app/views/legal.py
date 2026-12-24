#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-28 21:31:00 (ywatanabe)"
# File: /home/ywatanabe/proj/scitex-hub/apps/public_app/views/legal.py
# ----------------------------------------
from __future__ import annotations

import os
from datetime import datetime

__FILE__ = "./apps/public_app/views/legal.py"
__DIR__ = os.path.dirname(__FILE__)
# ----------------------------------------

"""
Legal Pages Views

Handles contact, privacy policy, terms of use, cookie policy, and the
特定商取引法に基づく表記 (Specified Commercial Transactions Act) pages.
"""

from django.conf import settings
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import translation

from .. import legal_v2
from ..pricing import annotate_jpy_reference, get_usd_jpy_rate, published_price_rows
from ..pricing_pages import rate_card
from ..services.inquiry_screening import form_context as inquiry_form_context
from ..services.inquiry_screening import held_back


def donate(request):
    """Donate page - support SciTeX development."""
    return render(request, "public_app/legal/donate.html")


def contact(request):
    """Contact page — three channels + a direct inquiry form.

    The form persists to the SAME ServiceInquiry model /services/ uses
    (the cash-runway inquiry path) and notifies the operator through
    scitex-notification (scitex-hub#1235). A 'type' field distinguishes support / sales / general so one
    backend can serve all three cards.
    """
    submitted = False
    errors: dict[str, str] = {}
    form = {"name": "", "email": "", "type": "support", "request": ""}

    if request.GET.get("about") == "sign-up-code":
        # From the page for the sign-up code, after a second try.
        form["email"] = (request.GET.get("email") or "").strip()[:200]
        form["request"] = translation.gettext(
            "I signed up, but the mail with the code does not arrive."
        )

    if request.method == "POST":
        form = {
            "name": (request.POST.get("name") or "").strip(),
            "email": (request.POST.get("email") or "").strip(),
            "type": (request.POST.get("type") or "support").strip(),
            "request": (request.POST.get("request") or "").strip(),
        }
        if not form["name"]:
            errors["name"] = translation.gettext("Please enter your name.")
        if not form["request"]:
            errors["request"] = translation.gettext("Please describe your inquiry.")
        if not errors:
            from ..models import ServiceInquiry

            inquiry = ServiceInquiry.objects.create(
                name=form["name"][:120],
                affiliation=form["email"][:200],
                request=f"[{form['type']}] {form['request']}",
                budget=form["type"][:120],
            )
            from ..services.inquiry_notification import (
                dispatch_inquiry_notification,
            )

            held = held_back(inquiry, request.POST, source="contact")
            if held:
                errors["send"] = held
            else:
                dispatch_inquiry_notification(inquiry, source="contact")
                submitted = True
                form = {"name": "", "email": "", "type": "support", "request": ""}

    return render(
        request,
        "public_app/legal/contact.html",
        {
            "submitted": submitted,
            "errors": errors,
            "form": form,
            **inquiry_form_context(),
        },
    )


_V2_TITLES = {
    ("terms", "ja"): "利用規約",
    ("terms", "en"): "Terms of Use",
    ("privacy", "ja"): "プライバシーポリシー",
    ("privacy", "en"): "Privacy Policy",
}


def _render_legal_v2(request, document: str, *, upcoming: bool = False):
    """The rewritten document (legal_v2), English governing, Japanese reference.

    ``upcoming`` is the public advance copy linked from the change notice: it
    says when the text takes effect instead of carrying the staff-preview note.
    """
    lang = legal_v2.choose_language(request)
    enabled = getattr(settings, "LEGAL_PAGES_V2_ENABLED", False)
    return render(
        request,
        "public_app/legal/v2/page.html",
        {
            "document": document,
            "lang": lang,
            "page_title": _V2_TITLES[(document, lang)],
            "body": legal_v2.render_document(document, lang),
            "preview": not enabled and not upcoming,
            "upcoming": upcoming,
            "effective_ja": legal_v2.date_ja(legal_v2.EFFECTIVE_DATE),
            "effective_en": legal_v2.date_en(legal_v2.EFFECTIVE_DATE),
            "effective_iso": legal_v2.EFFECTIVE_DATE.isoformat(),
        },
    )


def _upcoming(request, document: str, current_url_name: str):
    """The new text for everyone, before it takes effect (linked from the notice).

    Once LEGAL_PAGES_V2_ENABLED is on the new text IS the current page, so the
    advance copy redirects there and old notice links keep working.
    """
    if getattr(settings, "LEGAL_PAGES_V2_ENABLED", False):
        query = request.META.get("QUERY_STRING", "")
        target = reverse(f"public_app:{current_url_name}")
        return redirect(f"{target}?{query}" if query else target)
    return _render_legal_v2(request, document, upcoming=True)


def terms_upcoming(request):
    """The new Terms of Use, readable before they take effect."""
    return _upcoming(request, "terms", "terms")


def privacy_upcoming(request):
    """The new Privacy Policy, readable before it takes effect."""
    return _upcoming(request, "privacy", "privacy")


def _current_legal_page(request, template: str):
    """The current (pre-v2) Terms/Privacy page, English first.

    English is the governing text, so the page opens in English whatever the
    browser or Hub language is; the Japanese reference translation is served
    only on request (``?lang=ja``), from the language switch on the page.
    """
    lang = "ja" if (request.GET.get("lang") or "").lower() == "ja" else "en"
    with translation.override(lang):
        return render(request, template, {"legal_lang": lang})


def privacy_policy(request):
    """Privacy policy page (the rewritten text when LEGAL_PAGES_V2_ENABLED)."""
    if legal_v2.v2_requested(request):
        return _render_legal_v2(request, "privacy")
    return _current_legal_page(request, "public_app/legal/privacy_policy.html")


def terms_of_use(request):
    """Terms of use page (the rewritten text when LEGAL_PAGES_V2_ENABLED)."""
    if legal_v2.v2_requested(request):
        return _render_legal_v2(request, "terms")
    return _current_legal_page(request, "public_app/legal/terms_of_use.html")


def cookie_policy(request):
    """Cookie policy page."""
    return render(request, "public_app/legal/cookie_policy.html")


#: Human-readable names for the FX suppliers ``get_usd_jpy_rate`` reports, so
#: the page can say where its yen estimate's rate comes from.
_FX_SOURCE_LABELS = {"open.er-api.com": "ExchangeRate-API (open.er-api.com)"}


def _fx_note_context(fx: dict, as_of_format: str) -> dict:
    """Display values for the page's FX note, from a ``get_usd_jpy_rate`` result.

    Pure: takes the supplier's result, returns the rate (1 decimal), the
    as-of date in ``as_of_format``, and the supplier's display name. Where
    the rate comes from is part of the disclosed method (operator
    2026-11-16: the page says how the rate is retrieved, that the yen is an
    estimate, and that actual billing differs).
    """
    as_of = fx.get("as_of", "")
    if as_of:
        try:
            as_of = datetime.strptime(as_of, "%a, %d %b %Y %H:%M:%S %z").strftime(
                as_of_format
            )
        except ValueError:
            pass  # show the supplier's own timestamp verbatim
    source = fx.get("source", "")
    return {
        "fx_rate": fx["rate"],
        "fx_rate_display": f"{fx['rate']:.1f}" if fx["rate"] else None,
        "fx_as_of_display": as_of,
        "fx_source_display": _FX_SOURCE_LABELS.get(source, source),
    }


def _tokushoho_context(as_of_format: str) -> dict:
    """Shared context for the tokushoho pages (JA legally-binding + EN reference).

    All values are config-driven (config/settings/settings_commerce.py,
    env keys SCITEX_HUB_COMPANY_*). Unfinalized values (public email) stay
    empty in the environment and the template renders an explicit 準備中 /
    "To be published" notice — never a fake value.

    Prices come from data/pricing.json, never from literals in the
    template — test_pricing_ssot.py scans this app's templates and views for
    hard-coded amounts. These are DISPLAY prices only, always in USD (the
    legacy BILLING_PLANS yen list is not rendered), and published_price_rows()
    already hides anything not yet for sale.

    ``as_of_format`` is a strftime pattern for the FX rate's as-of date —
    the JA page renders it JST-style (%Y年%m月%d日), the EN page in a
    locale-neutral form. Callers that need the pricing layer's call-time
    gettext to bake Japanese strings into the row context (the JA page)
    invoke this from INSIDE ``translation.override("ja")``; the EN page
    invokes it from the default (English) locale.
    """
    context = {
        "company_name": settings.COMPANY_NAME,
        "company_representative": settings.COMPANY_REPRESENTATIVE,
        "company_address": settings.COMPANY_ADDRESS,
        "company_phone": settings.COMPANY_PHONE,
        "company_contact_email": settings.COMPANY_CONTACT_EMAIL,
    }
    rows = published_price_rows()
    # The yen reference is a DERIVED ARTIFACT (USD is the SSoT): fetch the
    # live rate and compute each row's yen from usd_amount × rate. The
    # rate + as-of date are shown on the page so the method is transparent.
    fx = get_usd_jpy_rate()
    annotate_jpy_reference(rows, fx["rate"])
    context.update(_fx_note_context(fx, as_of_format))
    context["published_price_rows"] = rows
    # The metered rates (storage tiers, egress, compute — the latter labelled
    # coming soon) are prices too, so the 特商法 page states them as well.
    context["rate_card"] = rate_card()
    return context


def tokushoho(request):
    """特定商取引法に基づく表記 (Specified Commercial Transactions Act).

    This is a JAPANESE legal page: it must read in Japanese regardless of the
    site's English-default policy, so the whole render is wrapped in
    translation.override("ja") — entered BEFORE _tokushoho_context() so the
    call-time gettext inside the pricing format layer bakes Japanese strings
    into the row context (rendered verbatim in the template).
    """
    with translation.override("ja"):
        context = _tokushoho_context(as_of_format="%Y年%m月%d日")
        return render(request, "public_app/legal/tokushoho.html", context)


def tokushoho_en(request):
    """English reference version of the 特定商取引法 disclosure.

    A supplementary, non-legally-binding translation for international
    readers. The legally binding disclosure for Japanese consumers remains
    the Japanese page (``tokushoho``) — this view renders the EN-sourced
    template under the site's default (English) locale, so no override is
    needed. The template carries a link back to the Japanese page.
    """
    # Locale-neutral as-of date: the EN page is not a JP legal artifact, so
    # show the rate's date as-is (the FX source's UTC timestamp) rather than
    # forcing JST.
    context = _tokushoho_context(as_of_format="%b %d, %Y")
    return render(request, "public_app/legal/tokushoho_en.html", context)


# EOF
