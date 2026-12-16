"""Academic-plan eligibility: one rule (data file + staff reviews), enforced at checkout.

No mocks: real Postgres via pytest-django; the only fake is a hand-rolled
Stripe client (Stripe test mode is the one allowed stand-in), which records
whether a Checkout Session was ever asked for.
"""

from __future__ import annotations

import json

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.infra.public_app import academic_eligibility as rules
from apps.infra.public_app.eligibility_models import AcademicReviewRequest
from apps.infra.public_app.services.billing_provider import BillingOperationRefused

FAKE_TEST_KEY = "sk_test_academic-eligibility-tests"  # pragma: allowlist secret
ACADEMIC_ROW = "subscription-student"
GENERAL_ROW = "subscription-general"


# --------------------------------------------------------------- the rule
@pytest.mark.parametrize(
    "value",
    [
        "someone@u-tokyo.ac.jp",
        "someone@cs.stanford.edu",
        "someone@ox.ac.uk",
        "someone@unimelb.edu.au",
        "someone@riken.jp",
        "someone@lab.mpg.de",
        "u-tokyo.ac.jp",
    ],
)
@pytest.mark.django_db
def test_academic_and_institution_domains_are_eligible(value):
    # Arrange: nothing to set up beyond the fixtures
    # Act
    answer = rules.check(value)
    # Assert
    assert answer.status == rules.ELIGIBLE


@pytest.mark.parametrize(
    "value", ["someone@gmail.com", "someone@yahoo.co.jp", "not-an-email", "a@b", ""]
)
@pytest.mark.django_db
def test_personal_providers_and_non_addresses_are_not_eligible(value):
    # Arrange: nothing to set up beyond the fixtures
    # Act
    answer = rules.check(value)
    # Assert
    assert answer.status == rules.NOT_ELIGIBLE


@pytest.mark.parametrize(
    "value", ["someone@example.com", "someone@uni-heidelberg.de", "x@ac.example.com"]
)
@pytest.mark.django_db
def test_an_unrecognised_domain_is_unknown(value):
    # Arrange: nothing to set up beyond the fixtures
    # Act
    answer = rules.check(value)
    # Assert
    assert (answer.status, answer.reason) == (rules.UNKNOWN, "unrecognised_domain")


@pytest.mark.django_db
def test_only_the_domain_is_kept_from_an_address():
    # Arrange: nothing to set up beyond the fixtures
    # Act
    answer = rules.check("Some.One@Lab.U-Tokyo.AC.JP")
    # Assert
    assert answer.domain == "lab.u-tokyo.ac.jp"


def test_the_rule_is_data_not_code():
    # Arrange
    data = json.loads(rules.DATA_PATH.read_text(encoding="utf-8"))
    # Act
    keys = {k for k in data if not k.startswith("_")}
    # Assert
    assert keys == {"academic_suffixes", "research_institutions", "personal_providers"}


@pytest.mark.django_db
def test_a_staff_approval_makes_the_domain_and_its_subdomains_eligible(
    django_user_model,
):
    # Arrange
    user = django_user_model.objects.create_user("req1", email="me@uni-heidelberg.de")
    AcademicReviewRequest.objects.create(
        user=user,
        email=user.email,
        domain="uni-heidelberg.de",
        status=AcademicReviewRequest.Status.APPROVED,
        reviewed_at=timezone.now(),
    )
    # Act
    answers = [
        rules.check(v) for v in ("x@uni-heidelberg.de", "y@ub.uni-heidelberg.de")
    ]
    # Assert
    assert [(a.status, a.reason) for a in answers] == [
        (rules.ELIGIBLE, "approved_by_review")
    ] * 2


@pytest.mark.django_db
def test_a_staff_rejection_makes_the_domain_not_eligible(django_user_model):
    # Arrange
    user = django_user_model.objects.create_user("req2", email="me@example.org")
    AcademicReviewRequest.objects.create(
        user=user,
        email=user.email,
        domain="example.org",
        status=AcademicReviewRequest.Status.REJECTED,
        reviewed_at=timezone.now(),
    )
    # Act
    answer = rules.check("other@example.org")
    # Assert
    assert (answer.status, answer.reason) == (rules.NOT_ELIGIBLE, "rejected_by_review")


@pytest.mark.django_db
def test_a_pending_request_decides_nothing(django_user_model):
    # Arrange
    user = django_user_model.objects.create_user("req3", email="me@example.net")
    rules.request_review(user, note="Example Institute, postdoc")
    # Act
    answer = rules.check(user.email)
    # Assert
    assert answer.status == rules.UNKNOWN


# ----------------------------------------------------------- the plan
def test_the_plan_that_needs_it_is_named_in_cloud_plan():
    # Arrange: nothing to set up beyond the fixtures
    # Act
    entry = rules.academic_plan_entry()
    # Assert
    assert (entry["id"], entry["catalog_id"]) == ("academic", ACADEMIC_ROW)


def test_only_the_academic_row_needs_an_academic_email():
    # Arrange: nothing to set up beyond the fixtures
    # Act
    needs = {
        row: rules.plan_requires_academic_email(row)
        for row in (ACADEMIC_ROW, GENERAL_ROW)
    }
    # Assert
    assert needs == {ACADEMIC_ROW: True, GENERAL_ROW: False}


# ------------------------------------------------- review requests (web)
@pytest.mark.django_db
def test_requesting_a_review_twice_records_one_request(django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(
        "rev1", password="pw-rev-1", email="me@example.net"
    )
    client = Client()
    client.force_login(user)
    url = reverse("public_app:billing_academic_review")
    # Act
    client.post(url, {"note": "Example Institute"})
    response = client.post(url, {"note": "again"})
    # Assert
    assert (
        response.status_code,
        AcademicReviewRequest.objects.filter(user=user, domain="example.net").count(),
    ) == (302, 1)


@pytest.mark.django_db
def test_a_known_domain_cannot_be_sent_for_review(django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(
        "rev2", password="pw-rev-2", email="me@gmail.com"
    )
    client = Client()
    client.force_login(user)
    # Act
    client.post(reverse("public_app:billing_academic_review"))
    # Assert
    assert not AcademicReviewRequest.objects.filter(user=user).exists()


@pytest.mark.django_db
def test_an_anonymous_visitor_cannot_request_a_review():
    # Arrange: nothing to set up beyond the fixtures
    # Act
    response = Client().post(reverse("public_app:billing_academic_review"))
    # Assert
    assert (response.status_code, AcademicReviewRequest.objects.count()) == (302, 0)


# ------------------------------------------------- checkout enforcement
class _Sessions:
    def __init__(self):
        self.created = []

    def create(self, **params):
        self.created.append(params)
        return {"url": "https://checkout.stripe.test/session"}


class _Checkout:
    def __init__(self):
        self.Session = _Sessions()


class FakeStripeClient:
    def __init__(self):
        self.checkout = _Checkout()


@pytest.fixture
def plans_open(settings):
    settings.SUBSCRIPTIONS_ENABLED = True
    settings.STRIPE_SECRET_KEY = FAKE_TEST_KEY
    settings.STRIPE_PRICE_IDS = {
        ACADEMIC_ROW: "price_academic",
        GENERAL_ROW: "price_general",
    }
    return settings


def _user(django_user_model, username, email, *, verified=True):
    from apps.infra.auth_app.models import EmailVerification

    user = django_user_model.objects.create_user(
        username, password="pw-ae-1", email=email
    )
    if verified:
        EmailVerification.objects.create(user=user, email=email, is_verified=True)
    return user


def _checkout(user, pricing_id, stripe_client):
    from apps.infra.public_app.services import plan_checkout

    return plan_checkout.start_checkout(
        user,
        pricing_id,
        stripe_client=stripe_client,
        success_url="https://hub.test/ok",
        cancel_url="https://hub.test/cancel",
        client_ip="203.0.113.7",
    )


def _attempt(user, pricing_id, stripe_client) -> str:
    try:
        _checkout(user, pricing_id, stripe_client)
    except BillingOperationRefused:
        return "refused"
    return "opened"


@pytest.mark.django_db
def test_academic_checkout_with_a_personal_email_is_refused_before_stripe(
    plans_open, django_user_model
):
    # Arrange
    user = _user(django_user_model, "co1", "me@gmail.com")
    stripe_client = FakeStripeClient()
    # Act
    outcome = _attempt(user, ACADEMIC_ROW, stripe_client)
    # Assert
    assert (outcome, stripe_client.checkout.Session.created) == ("refused", [])


@pytest.mark.django_db
def test_academic_checkout_with_an_unverified_academic_email_is_refused(
    plans_open, django_user_model
):
    # Arrange
    user = _user(django_user_model, "co2", "me@u-tokyo.ac.jp", verified=False)
    stripe_client = FakeStripeClient()
    # Act
    outcome = _attempt(user, ACADEMIC_ROW, stripe_client)
    # Assert
    assert (outcome, stripe_client.checkout.Session.created) == ("refused", [])


@pytest.mark.django_db
def test_academic_checkout_with_a_verified_academic_email_opens_stripe(
    plans_open, django_user_model
):
    # Arrange
    user = _user(django_user_model, "co3", "me@u-tokyo.ac.jp")
    stripe_client = FakeStripeClient()
    # Act
    _checkout(user, ACADEMIC_ROW, stripe_client)
    # Assert
    assert stripe_client.checkout.Session.created[0]["line_items"] == [
        {"price": "price_academic", "quantity": 1}
    ]


@pytest.mark.django_db
def test_general_checkout_does_not_ask_for_an_academic_email(
    plans_open, django_user_model
):
    # Arrange
    user = _user(django_user_model, "co4", "me@gmail.com")
    stripe_client = FakeStripeClient()
    # Act
    _checkout(user, GENERAL_ROW, stripe_client)
    # Assert
    assert len(stripe_client.checkout.Session.created) == 1


@pytest.mark.django_db
def test_the_direct_subscription_path_refuses_too(plans_open, django_user_model):
    # Arrange
    from apps.infra.public_app.services.stripe_provider import StripeBillingProvider

    user = _user(django_user_model, "co5", "me@gmail.com")
    provider = StripeBillingProvider(
        secret_key=FAKE_TEST_KEY,
        webhook_secret="whsec_academic-tests",  # pragma: allowlist secret
        price_ids={ACADEMIC_ROW: "price_academic"},
        stripe_client=FakeStripeClient(),
    )
    # Act
    call = lambda: provider.start_subscription(user, pricing_id=ACADEMIC_ROW)  # noqa: E731
    # Assert
    with pytest.raises(BillingOperationRefused):
        call()


# ------------------------------------------------- the check UI
@pytest.mark.django_db
def test_the_pricing_page_shows_the_check_and_a_no_js_answer(client):
    # Arrange: nothing to set up beyond the fixtures
    # Act
    response = client.get(
        reverse("public_app:pricing"), {"academic_email": "me@ox.ac.uk"}
    )
    html = response.content.decode()
    # Assert
    assert (
        'id="academic-eligibility"' in html,
        'data-academic-result="eligible"' in html,
        "(ox.ac.uk)" in html,
    ) == (True, True, True)


@pytest.mark.django_db
def test_billing_blocks_the_academic_upgrade_for_a_personal_email(
    plans_open, django_user_model
):
    # Arrange
    user = _user(django_user_model, "ui1", "me@gmail.com")
    client = Client()
    client.force_login(user)
    # Act
    html = client.get(reverse("accounts_app:billing")).content.decode()
    # Assert
    assert (
        f'data-plan-refusal="{ACADEMIC_ROW}"' in html,
        f'data-plan-refusal="{GENERAL_ROW}"' in html,
        'data-academic-result="not_eligible"' in html,
    ) == (True, False, True)


@pytest.mark.django_db
def test_billing_offers_a_review_for_an_unknown_domain(plans_open, django_user_model):
    # Arrange
    user = _user(django_user_model, "ui2", "me@uni-heidelberg.de")
    client = Client()
    client.force_login(user)
    # Act
    html = client.get(reverse("accounts_app:billing")).content.decode()
    # Assert
    assert 'data-academic-review="form"' in html


@pytest.mark.django_db
def test_the_check_script_reads_the_api_envelope_it_gets(client):
    # Arrange: the API answers one resource as {"data": {...}}
    envelope = set(client.get("/api/v1/hub/academic-eligibilities/ox.ac.uk").json())
    # Act
    html = client.get(reverse("public_app:pricing")).content.decode()
    # Assert
    assert (envelope, "res.d.data" in html) == ({"data"}, True)
