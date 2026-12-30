"""An organisation's Billing page (operator ruling 2026-12-22, uid 3522, option 2a).

Its administrators see the organisation's credit balance, plan, monthly cap
and this month's usage, all read from the organisation's service account
(the account its plan pays through). A member is refused with a sentence
naming the administrators. There is no buy button while purchasing is off,
and with it on the button is exactly the personal Billing page's.

Real users, organisations, memberships, ledger entries and workload rows
through Django's test client; the one Stripe stand-in is a recording client
for the checkout call (no network), as in the personal page's tests. No mocks.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from babel.messages.pofile import read_po
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from apps.infra.organizations_app.models import Organization, OrganizationMembership
from apps.infra.organizations_app.service_account import service_account_for
from apps.infra.spend_app.credits import ledger
from apps.infra.spend_app.models import BillingAccountState
from tests.config.test_i18n_home_get_started_api_keys import JA_CATALOG, _msgids

pytestmark = pytest.mark.django_db

FAKE_TEST_KEY = "sk_test_not-a-real-key-for-org-billing"  # pragma: allowlist secret
PACK = {"id": "pack-test", "credit_usd": "5.00", "price_usd": "5.00"}


@pytest.fixture
def credits(settings):
    """Purchasing OFF (the default); a test switches it on with ``_open``."""
    settings.STRIPE_SECRET_KEY = FAKE_TEST_KEY
    settings.SUBSCRIPTIONS_ENABLED = False
    settings.CREDITS = {
        "free_monthly_grant_usd": "1.00",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {},
        "purchases_enabled": False,
        "packs": [PACK],
    }
    return settings


def _open(settings) -> None:
    settings.CREDITS = {**settings.CREDITS, "purchases_enabled": True}


def _name(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def _verified(username: str) -> User:
    from apps.infra.auth_app.models import EmailVerification

    user = User.objects.create_user(
        username, password="x-org-bill-1", email=f"{username}@example.com"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    return user


def _lab():
    """An organisation with an administrator and a member."""
    org = Organization.objects.create(name="Lab", slug=_name("lab"))
    admin, member = _verified(_name("boss")), _verified(_name("mem"))
    OrganizationMembership.objects.create(user=admin, organization=org, role="admin")
    OrganizationMembership.objects.create(user=member, organization=org)
    return org, admin, member


def _client(user, language="en") -> Client:
    client = Client()
    client.force_login(user)
    client.cookies[django_settings.LANGUAGE_COOKIE_NAME] = language
    return client


def _page(user, org, language="en"):
    return _client(user, language).get(org.get_billing_url())


def _pack_button(html: str) -> str:
    match = re.search(
        r'<button[^>]*data-credit-pack="pack-test"[^>]*>.*?</button>', html, re.S
    )
    return match.group(0) if match else ""


# --- what an administrator sees ----------------------------------------------


def test_an_administrator_sees_the_organisation_s_balance(credits):
    # Arrange
    org, admin, _member = _lab()
    ledger.purchase(service_account_for(org), Decimal("5"), idempotency_key=_name("p"))
    # Act
    html = _page(admin, org).content.decode()
    # Assert
    assert [
        m
        for m in (
            f'data-org-billing="{org.slug}"',
            'data-credit-total="5.0000"',
            'data-credit-entry="purchase"',
        )
        if m not in html
    ] == []


def test_an_administrator_sees_the_organisation_s_plan_and_usage(credits):
    # Arrange: one 30-minute, 4-core run of the organisation's Workspace
    from apps.workspace.console_app.models import WorkloadSession

    org, admin, _member = _lab()
    now = timezone.now()
    WorkloadSession.objects.create(
        user=service_account_for(org),
        workload=WorkloadSession.WORKLOAD_JOB,
        host="test",
        started_at=now - timedelta(minutes=30),
        stopped_at=now,
        cpus=4,
    )
    # Act
    html = _page(admin, org).content.decode()
    compute = re.search(r'<tr data-usage-line="compute">.*?</tr>', html, re.S)
    # Assert
    assert (
        "data-org-billing-plan=" in html,
        "data-org-billing-cap=" in html,
        compute is not None and "2.00 core-hours" in compute.group(0),
    ) == (True, True, True)


def test_a_restricted_organisation_s_page_says_its_runs_are_refused(credits):
    # Arrange
    org, admin, _member = _lab()
    BillingAccountState.objects.create(
        user=service_account_for(org), state="restricted"
    )
    # Act
    html = _page(admin, org).content.decode()
    # Assert
    assert (
        f"New runs of {org.name}'s projects are refused: its account is "
        "restricted because a payment did not go through."
    ) in html


def test_an_organisation_that_has_not_run_yet_says_so_and_gets_no_account(credits):
    # Arrange
    org, admin, _member = _lab()
    # Act
    html = _page(admin, org).content.decode()
    org.refresh_from_db()
    # Assert
    assert ('data-org-billing-account="none"' in html, org.service_account_id) == (
        True,
        None,
    )


# --- who may see it ------------------------------------------------------------


def test_a_member_is_refused_with_the_administrators_named(credits):
    # Arrange
    org, admin, member = _lab()
    # Act
    response = _page(member, org)
    # Assert
    assert (response.status_code, response.content.decode().count(admin.username)) == (
        403,
        2,  # the sentence and its data attribute
    )


def test_a_member_never_sees_the_balance(credits):
    # Arrange
    org, _admin, member = _lab()
    ledger.purchase(service_account_for(org), Decimal("5"), idempotency_key=_name("p"))
    # Act
    html = _page(member, org).content.decode()
    # Assert
    assert ("data-credit-total" in html, "Only administrators of" in html) == (
        False,
        True,
    )


def test_someone_outside_the_organisation_gets_not_found(credits):
    # Arrange
    org, _admin, _member = _lab()
    stranger = _verified(_name("out"))
    # Act
    response = _page(stranger, org)
    # Assert
    assert response.status_code == 404


# --- buying: the personal page's one switch ------------------------------------


def test_no_buy_button_while_purchasing_is_off(credits):
    # Arrange
    org, admin, _member = _lab()
    service_account_for(org)
    # Act
    html = _page(admin, org).content.decode()
    # Assert
    assert ('data-billing-purchases="coming-soon"' in html, _pack_button(html)) == (
        True,
        "",
    )


def test_the_buy_button_is_the_personal_page_s_when_purchasing_is_on(credits):
    # Arrange
    _open(credits)
    org, admin, _member = _lab()
    service_account_for(org)
    # Act
    org_html = _page(admin, org).content.decode()
    own_html = _client(admin).get("/accounts/settings/billing/").content.decode()
    # Assert
    assert (
        _pack_button(org_html) != "",
        _pack_button(org_html) == _pack_button(own_html),
        f'action="{org.get_billing_url()}buy/"' in org_html,
    ) == (True, True, True)


def test_buying_while_purchasing_is_off_charges_nothing_and_creates_nothing(credits):
    # Arrange
    org, admin, _member = _lab()
    client = _client(admin)
    # Act
    response = client.post(f"{org.get_billing_url()}buy/", {"pack": PACK["id"]})
    html = client.get(org.get_billing_url()).content.decode()
    org.refresh_from_db()
    # Assert
    assert (
        response.status_code,
        response["Location"],
        "Payments are coming soon. Nothing was charged." in html,
        org.service_account_id,
    ) == (302, org.get_billing_url(), True, None)


def test_a_member_cannot_buy_for_the_organisation(credits):
    # Arrange
    _open(credits)
    org, _admin, member = _lab()
    # Act
    response = _client(member).post(
        f"{org.get_billing_url()}buy/", {"pack": PACK["id"]}
    )
    # Assert
    assert response.status_code == 403


class _RecordingStripe:
    """Records the Checkout Session the Hub asks for; calls nothing."""

    def __init__(self):
        self.created = []
        self.checkout = SimpleNamespace(Session=self)

    def create(self, **params):
        self.created.append(params)
        return {"id": "cs_test_org_billing", "url": "https://checkout.test/s"}


def test_an_administrator_pays_and_the_organisation_is_credited(credits):
    # Arrange
    from apps.infra.spend_app.credits import purchase

    _open(credits)
    org, admin, _member = _lab()
    account = service_account_for(org)
    stripe = _RecordingStripe()
    # Act
    purchase.start_checkout(
        account,
        PACK["id"],
        stripe_client=stripe,
        success_url="https://s/",
        cancel_url="https://c/",
        buyer=admin,
    )
    params = stripe.created[0]
    purchase.apply_paid_session(
        {
            "id": "cs_test_org_billing",
            "mode": "payment",
            "payment_status": "paid",
            "amount_total": 500,
            "currency": "usd",
            "client_reference_id": params["client_reference_id"],
            "metadata": params["metadata"],
        }
    )
    # Assert
    assert (
        params["customer_email"],
        params["metadata"]["buyer_pk"],
        ledger.balance(account).paid_usd,
        ledger.balance(admin).paid_usd,
    ) == (admin.email, str(admin.pk), Decimal("5.00"), Decimal("0"))


# --- links and Japanese ----------------------------------------------------------


def test_the_organisation_page_links_its_billing_for_an_administrator(credits):
    # Arrange
    org, admin, member = _lab()
    # Act
    as_admin = _client(admin).get(org.get_absolute_url()).content.decode()
    as_member = _client(member).get(org.get_absolute_url()).content.decode()
    # Assert
    assert (
        "data-org-billing-link" in as_admin,
        "data-org-billing-link" in as_member,
    ) == (
        True,
        False,
    )


SOURCES = [
    "apps/infra/organizations_app/templates/organizations_app/settings/billing_section.html",
    "apps/infra/organizations_app/templates/organizations_app/billing_refused.html",
    "apps/infra/organizations_app/templates/organizations_app/settings/settings_nav.html",
    "apps/infra/spend_app/templates/spend_app/partials/credit_balance_card.html",
    "apps/infra/spend_app/templates/spend_app/partials/add_credit_card.html",
    "apps/infra/spend_app/templates/spend_app/partials/credit_history_card.html",
]


@pytest.mark.parametrize("relative_path", SOURCES)
def test_every_string_of_the_page_has_a_japanese_translation(relative_path):
    # Arrange
    with JA_CATALOG.open(encoding="utf-8") as handle:
        catalog = read_po(handle, locale="ja")
    # Act
    missing = [
        msgid
        for context, msgid in _msgids(relative_path)
        if not (entry := catalog.get(msgid, context=context))
        or not entry.string
        or entry.fuzzy
    ]
    # Assert
    assert missing == []


def test_the_page_reads_in_japanese(credits, compiled_catalogs):
    # Arrange
    org, admin, _member = _lab()
    service_account_for(org)
    # Act
    ja = _page(admin, org, "ja").content.decode()
    # Assert
    assert (
        f"{org.name} のプランが、SciTeX Workspace" in ja,
        "クレジット残高" in ja,
        "plan pays for the runs" in ja,
    ) == (True, True, False)
