"""The rewritten Terms of Use and Privacy Policy (behind LEGAL_PAGES_V2_ENABLED).

Each document is one Markdown file per language under
``templates/public_app/legal/v2/`` (``terms_ja.md``, ``terms_en.md``,
``privacy_ja.md``, ``privacy_en.md``). A file is a Django template first —
every company detail, plan figure, credit pack and rate limit is a variable
from :func:`legal_facts`, never typed into the text — and Markdown second.
The English text is the governing version; the Japanese one is a reference
translation (operator 2026-12-16). Each document says so in its own clause.

Where each figure comes from (one owner each; nothing is restated here):

* company name, representative, address, contact email —
  ``settings.COMPANY_*`` (the same values as the 特商法 page);
* Free plan storage and monthly credit, credit packs, compile fee —
  :func:`plan_facts.plan_facts` (enforced quota, credit ledger, ``CREDITS``);
* global free budget — ``CREDITS["free_usage_cap_usd"]``;
* keyless API limits — ``SCITEX_API_RATE_BUCKETS["public"]``;
* paid plans (price, trial, storage, included credit, spend cap) —
  ``data/pricing.json`` rows :data:`PAID_PLAN_IDS`;
* payment grace and running-work grace — ``SPEND_CONTROLS``;
* the company that answers free messages — ``SCITEX_FUNDED_CHAT_PROVIDER``,
  named only while ``LEGAL_NAMES_FREE_AI`` is on.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import markdown
from django.conf import settings
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.safestring import SafeString, mark_safe

from .plan_facts import plan_facts, usd_text
from .pricing import load_pricing

#: The documents and languages served. English governs.
DOCUMENTS = ("terms", "privacy")
LANGUAGES = ("en", "ja")

#: Served unless the reader asks for Japanese or reads the site in Japanese.
DEFAULT_LANGUAGE = "en"

#: The paid SciTeX Cloud plans, as pricing.json rows, in display order.
PAID_PLAN_IDS = ("subscription-student", "subscription-general")

#: The date each document's text was last changed. Move it with every text change.
LAST_UPDATED = {"terms": date(2026, 12, 25), "privacy": date(2026, 12, 25)}

#: The date the current text takes effect (the documents' supplementary
#: provision). Registered users are notified in advance by the official notice
#: ``terms-privacy-2026-12-30`` (auth_app/user_notices); the text is readable
#: before then at /terms/upcoming/ and /privacy/upcoming/.
EFFECTIVE_DATE = date(2026, 12, 30)


def date_ja(value: date) -> str:
    """``2026年12月30日``."""
    return f"{value.year}年{value.month}月{value.day}日"


def date_en(value: date) -> str:
    """``December 30, 2026``."""
    return f"{value:%B} {value.day}, {value.year}"


_MARKDOWN_EXTENSIONS = ("attr_list", "tables", "sane_lists")


def _usd(value) -> str:
    return usd_text(Decimal(str(value)))


def _paid_plan(row: dict) -> dict:
    attrs = row.get("attributes") or {}
    cap = attrs.get("spend_cap") or {}
    trial = attrs.get("free_trial") or {}
    return {
        "id": row["id"],
        "name": row["label"],
        "price": _usd(row["amount"]),
        "trial_days": trial.get("days") or 0,
        "storage_gb": (attrs.get("included_storage") or {}).get("amount"),
        "credit": _usd((attrs.get("included_compute_credit") or {}).get("amount", 0)),
        "cap_default": _usd(cap.get("default_usd", 0)),
        "cap_max": _usd(cap.get("max_usd", 0)),
        "academic": bool(attrs.get("eligibility")),
    }


#: provider id -> the company's name and its country (en, ja). A provider that is
#: not here must be added before it answers free messages: the policy names it.
_FREE_AI_COMPANIES = {
    "groq": ("Groq, Inc.", "United States", "米国"),
    "openai": ("OpenAI", "United States", "米国"),
    "anthropic": ("Anthropic", "United States", "米国"),
    "mistral": ("Mistral AI", "France", "フランス"),
}


def _free_ai() -> dict | None:
    """The company that gets the free messages.

    None while there are none, or while ``LEGAL_NAMES_FREE_AI`` is off.
    """
    if not getattr(settings, "LEGAL_NAMES_FREE_AI", False):
        return None
    if not getattr(settings, "SCITEX_FUNDED_CHAT_ENABLED", False):
        return None
    provider = (getattr(settings, "SCITEX_FUNDED_CHAT_PROVIDER", "") or "").lower()
    if not provider:
        return None
    name, country_en, country_ja = _FREE_AI_COMPANIES[provider]
    return {"name": name, "country_en": country_en, "country_ja": country_ja}


def legal_facts(catalog: dict | None = None) -> dict:
    """Every value the legal texts state, read from its owner.

    ``catalog`` is the parsed pricing.json (default: :func:`load_pricing`).
    """
    facts = plan_facts()
    catalog = catalog if catalog is not None else load_pricing()
    rows = {row["id"]: row for row in catalog["published_prices"]}
    missing = [pid for pid in PAID_PLAN_IDS if pid not in rows]
    if missing:
        raise KeyError(
            f"pricing.json has no row {missing}; the Terms state the paid plans "
            "from these rows and must not render without them."
        )
    anon = (getattr(settings, "SCITEX_API_RATE_BUCKETS", {}) or {}).get("public", {})
    spend = getattr(settings, "SPEND_CONTROLS", {}) or {}
    return {
        "company_name": settings.COMPANY_NAME,
        "company_representative": settings.COMPANY_REPRESENTATIVE,
        "company_address": settings.COMPANY_ADDRESS,
        "contact_email": settings.COMPANY_CONTACT_EMAIL,
        "free_ai": _free_ai(),
        "currency": catalog["currency"],
        "tax_included": bool(catalog.get("tax_included")),
        "free": {
            "name": facts.free.name,
            "storage_gb": facts.storage_gb,
            "credit": usd_text(facts.compute_credit_usd),
        },
        "free_budget": _usd(settings.CREDITS["free_usage_cap_usd"]),
        "anon_per_minute": anon.get("per_minute"),
        "anon_per_hour": anon.get("per_hour"),
        "anon_per_day": anon.get("per_day"),
        "paid_plans": [_paid_plan(rows[pid]) for pid in PAID_PLAN_IDS],
        "packs": [pack.price_text for pack in facts.packs],
        "packs_credit_equals_price": facts.packs_credit_equals_price,
        "compile_fee": facts.compile_fee_text,
        "search_fee": facts.search_fee_text,
        "payment_grace_days": spend.get("payment_grace_days"),
        "running_grace_minutes": spend.get("running_grace_minutes"),
        "effective_iso": EFFECTIVE_DATE.isoformat(),
        "effective_ja": date_ja(EFFECTIVE_DATE),
        "effective_en": date_en(EFFECTIVE_DATE),
    }


def render_markdown_source(document: str, lang: str, facts: dict | None = None) -> str:
    """The document's Markdown with every variable filled in (for review copies)."""
    if document not in DOCUMENTS or lang not in LANGUAGES:
        raise ValueError(f"unknown legal document {document!r} / {lang!r}")
    return render_to_string(
        f"public_app/legal/v2/{document}_{lang}.md",
        {
            **(facts if facts is not None else legal_facts()),
            "updated_ja": date_ja(LAST_UPDATED[document]),
            "updated_en": date_en(LAST_UPDATED[document]),
        },
    )


def render_document(document: str, lang: str) -> SafeString:
    """The document as HTML. The source is our own template, so it is trusted."""
    source = render_markdown_source(document, lang)
    return mark_safe(  # noqa: S308 - our template, values from settings
        markdown.markdown(source, extensions=list(_MARKDOWN_EXTENSIONS))
    )


def choose_language(request) -> str:
    """What ``?lang=`` asks for, else the language the reader uses the site in.

    English stays the governing text (operator 2026-12-16): the Japanese page
    says so at its top and links the English one.
    """
    requested = (request.GET.get("lang") or "").lower()
    if requested in LANGUAGES:
        return requested
    if (translation.get_language() or "").startswith("ja"):
        return "ja"
    return DEFAULT_LANGUAGE


def v2_requested(request) -> bool:
    """Serve the new text: the setting is on, or a staff member previews it."""
    if getattr(settings, "LEGAL_PAGES_V2_ENABLED", False):
        return True
    user = getattr(request, "user", None)
    return request.GET.get("preview") == "v2" and bool(
        user is not None and getattr(user, "is_staff", False)
    )
