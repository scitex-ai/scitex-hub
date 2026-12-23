"""Rendered policy guard for the landing-page signup funnel.

BETA DECISION 2026-12-15 (supersedes the column rule below): the table shows
the free Cloud plan (one "Start free" CTA, no card needed), ONE paid column
with the Academic and General prices marked "Coming soon" (no action until
subscriptions are sold), and the two Self-Hosted licenses.

POLICY CHANGE, operator decision 2026-12-04 (card
hub-ux-pricing-story-inconsistent-20261204): SciTeX Cloud is ONE free plan plus
prepaid credits, no subscriptions, card payment not live yet. The landing
pricing card is the unified compare-plans table (operator-authored commit
662f236fc) WITHOUT the paid Cloud column while subscriptions are off: the free
Cloud plan (name and storage from settings.CLOUD_PLAN / the enforced quota)
and the two Self-Hosted licenses, one CTA per column — never a hand-written
copy. The card shows one generic signup CTA ("Create a free account") and NO
card-required copy.

The previous policy pinned here (Cloud 30-day-trial funnel entry, "Card
required at signup", Free pane dropped) contradicted the SSoT and is retired.
The /auth/signup/ half of this guard moved to
tests/apps/public_app/test_card_required_copy.py, which renders the real page
through the real URLconf (the old version patched allauth's provider list).

These tests render the complete landing page in both supported languages;
source-word checks alone previously blessed contradictory copy hidden in an
included pricing partial.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.test import RequestFactory, override_settings
from django.urls import include, path
from django.utils import translation

from apps.infra.public_app.pricing import (
    load_pricing,
    published_price_rows,
)

# The provenance section asks the database whether there is a public example
# paper to show (public_app.templatetags.demo_link).
pytestmark = pytest.mark.django_db

REPO = Path(__file__).resolve().parents[2]

def _expected_unified_table(language: str) -> tuple:
    """Unified compare-plans table (operator 662f236fc) without the paid
    Cloud column: the free Cloud plan, then Self-Hosted AGPL / Enterprise.
    Name and storage come from the plan story's SSOT (plan_facts)."""
    from apps.infra.public_app.plan_facts import plan_facts

    with translation.override(language):
        facts = plan_facts()
    if language == "en":
        return (
            facts.name,
            "Start free",
            "$19/mo",
            "$39/mo",
            "Coming soon",
            "Get the source",
            "Contact us",
            f"{facts.storage_gb} GB included",
        )
    return (
        facts.name,
        "無料で始める",
        "$19/mo",
        "$39/mo",
        "ソースを取得",
        "お問い合わせ",
        "無料",
        f"{facts.storage_gb} GB 込み",
    )


# The retired "Pro" column and its academic discount (the Academic plan is
# its own price now, beta decision 2026-12-15).
RETIRED_PAID_PLAN_COPY = (
    "SciTeX® Cloud Pro",
    "Start with Pro",
    "Pro で始める",
    "academic (50% off)",
    "アカデミック (50% オフ)",
)

EXPECTED_FREE_SIGNUP_CTA = {
    "en": "Start free",
    "ja": "無料で始める",
}

# The free column states that no card is needed.
NO_CARD_NEEDLE = {"en": "No card needed.", "ja": "カード不要"}

# Copy that demanded a card at signup. Retired 2026-09-30 (Free-on-Cool).
RETIRED_CARD_REQUIRED_COPY = (
    "Card required at signup",
    "no charge during the trial",
    "Start your 30-day trial",
    "登録時にカードの登録が必要です",
    "トライアル期間中は課金されません",
)


def _empty_response(_request, **_kwargs):
    return HttpResponse()


# Minimal URL contract for whole-template rendering without importing optional
# workspace packages. Reversal is presentation plumbing, not this policy.
# ("open_source": the landing open-source section links it since #1007.)
_PUBLIC_NAMES = (
    "about",
    "api_docs",
    "contact",
    "contributors",
    "cookies",
    "demo",
    "demos",
    "donate",
    "open_source",
    "landing-github-counts",
    "pricing",
    "privacy",
    "publications",
    "recruit",
    "releases",
    "server_status",
    "services",
    "setup",
    "terms",
    "tokushoho",
    "tokushoho_en",
)
urlpatterns = [
    path("i18n/setlang/", _empty_response, name="set_language"),
    # The global header's search palette reverses this for its data-endpoint.
    path("api/search/", _empty_response, name="api_header_search"),
    path(
        "auth/",
        include(
            (
                [
                    path("signup/", _empty_response, name="signup"),
                    path("login/", _empty_response, name="signin"),
                ],
                "auth_app",
            ),
            namespace="auth_app",
        ),
    ),
    path(
        "public/",
        include(
            (
                [
                    path(f"{name}/", _empty_response, name=name)
                    for name in _PUBLIC_NAMES
                ],
                "public_app",
            ),
            namespace="public_app",
        ),
    ),
    path(
        "accounts/",
        include(
            ([path("profile/", _empty_response, name="profile_edit")], "accounts_app"),
            namespace="accounts_app",
        ),
    ),
    path(
        "dev/",
        include(
            (
                [
                    path("design/", _empty_response, name="design"),
                    path(
                        "tests/<str:category>/", _empty_response, name="tests_category"
                    ),
                ],
                "dev_app",
            ),
            namespace="dev_app",
        ),
    ),
]


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    result = subprocess.run(
        [sys.executable, str(REPO / "scripts/i18n/compile_catalogs.py")],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()


def _request(path: str):
    request = RequestFactory().get(path)
    request.user = AnonymousUser()
    request.session = {}
    return request


@override_settings(ROOT_URLCONF=__name__)
def _rendered_landing(language: str) -> str:
    # The context must be built INSIDE the override: published_price_rows()
    # localizes price/price_note/included/storage at CALL time (2026-09-11),
    # so baking it under the ambient test language would pin the wrong
    # language into the render and make the test fail (or worse, pass) for
    # reasons unrelated to what it asserts.
    from apps.infra.public_app.pricing import tier_rows
    from apps.infra.public_app.views.landing import _pricing_rows_for_landing

    pricing = load_pricing()
    request = _request("/landing/")
    with translation.override(language):
        from apps.infra.public_app.pricing import plan_comparison

        sub_rows = _pricing_rows_for_landing()
        context = {
            "sub_rows": sub_rows,
            "onprem_tier": next(
                (t for t in tier_rows() if t["id"] == "selfhosted"), None
            ),
            "tax_note": pricing.get("tax_note", ""),
            "pricing_notes": pricing["notes"],
            # Unified compare-plans table (662f236fc): the pricing partial
            # renders plan_comparison, never sub_rows alone. Built INSIDE
            # the override like published_price_rows() — it localizes every
            # cell at CALL time.
            "plan_comparison": plan_comparison(),
        }
        return render_to_string("public_app/landing.html", context, request=request)


def _visible_text(html: str) -> str:
    html = re.sub(r"<!--.*?-->|<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _section(html: str, section_id: str) -> str:
    match = re.search(
        rf'<section\b[^>]*id="{re.escape(section_id)}".*?</section>', html, re.S
    )
    assert match, f"rendered landing has no {section_id!r} section"
    return match.group()


@pytest.mark.parametrize("language", ["en", "ja"])
def test_complete_landing_keeps_the_unified_table_visible(language):
    """Deletion-sensitive: columns, CTAs, prices, and storage must exist."""
    # Arrange
    expected = _expected_unified_table(language)
    # Act
    visible = _visible_text(_rendered_landing(language))
    # Assert
    assert [value for value in expected if value not in visible] == []


@pytest.mark.parametrize("language", ["en", "ja"])
def test_complete_landing_has_no_paid_cloud_plan_column(language):
    # Arrange
    retired = RETIRED_PAID_PLAN_COPY
    # Act
    visible = _visible_text(_rendered_landing(language))
    # Assert
    assert [value for value in retired if value in visible] == []


@pytest.mark.parametrize("language", ["en", "ja"])
def test_landing_pricing_states_no_card_for_the_free_plan(language):
    # Arrange: the Free column CTA is a generic signup and says no card is
    # needed (the paid plans' card requirement is theirs, coming soon).
    expected = (EXPECTED_FREE_SIGNUP_CTA[language], NO_CARD_NEEDLE[language])
    # Act
    pricing = _visible_text(_section(_rendered_landing(language), "pricing"))
    # Assert
    assert [value for value in expected if value not in pricing] == []


@pytest.mark.parametrize("language", ["en", "ja"])
def test_landing_pricing_drops_the_card_required_copy(language):
    # Arrange
    retired = RETIRED_CARD_REQUIRED_COPY
    # Act
    visible = _visible_text(_section(_rendered_landing(language), "pricing"))
    # Assert
    assert [term for term in retired if term in visible] == []


def test_pricing_ctas_are_generic_signup_not_paid_activation():
    # Arrange: the unified table carries one CTA per column; the one live
    # Cloud CTA ("Start free") is the generic /auth/signup/, never a
    # paid-activation or trial-start URL (the paid column has no link while
    # its plans are coming soon).
    pattern = r'<a href="([^"]+)"[^>]*class="btn[^"]*btn-block">'
    # Act
    section = _section(_rendered_landing("en"), "pricing")
    hrefs = re.findall(pattern, section)
    visible = _visible_text(section)
    # Assert
    assert (hrefs.count("/auth/signup/"), "Start free" in visible) == (
        1,
        True,
    )


@pytest.mark.parametrize(
    ("language", "template", "forbidden"),
    [
        ("en", "{gb} GB Cool storage included", "ストレージ"),
        ("ja", "Cool ストレージ {gb} GB 込み", "storage"),
    ],
)
def test_runtime_pricing_values_follow_the_active_language(
    language, template, forbidden
):
    """Call-time localization in published_price_rows() (2026-09-11)."""
    # Arrange
    from apps.infra.public_app.plan_facts import plan_facts

    row_id = "subscription-free"
    expected = template.format(gb=plan_facts().storage_gb)
    # Act
    with translation.override(language):
        rendered = [
            row["storage"] for row in published_price_rows() if row["id"] == row_id
        ][0]
    # Assert
    assert (rendered == expected, forbidden in rendered) == (True, False)


def test_english_pricing_has_no_japanese_literals():
    # Arrange
    japanese = re.compile(r"[぀-ヿ㐀-鿿]")
    # Act
    pricing = _visible_text(_section(_rendered_landing("en"), "pricing"))
    # Assert
    assert japanese.search(pricing) is None


def test_japanese_landing_renders_the_japanese_pricing_strings():
    """The JA landing shows the Japanese renderings of the EN-source SSoT."""
    # Arrange
    from apps.infra.public_app.plan_facts import plan_facts

    expected = (
        "無料で始める",
        "ソースを取得",
        "お問い合わせ",
        f"{plan_facts().storage_gb} GB 込み",
        "セルフホスト",
    )
    # Act
    pricing = _visible_text(_section(_rendered_landing("ja"), "pricing"))
    # Assert
    assert [value for value in expected if value not in pricing] == []
