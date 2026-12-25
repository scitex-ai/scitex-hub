"""The storage a person may use is that of their plan, enforced and shown alike."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone

from apps.infra.public_app.models import PlanSubscription
from apps.infra.public_app.plan_facts import free_storage_gb, plan_facts
from apps.infra.spend_app.services import catalog, gate
from apps.workspace.console_app.models import UserQuota

pytestmark = pytest.mark.django_db

PRO = "subscription-general"
FREE_GB = 16


@pytest.fixture
def root(user, settings, tmp_path):
    settings.BASE_DIR = tmp_path
    path = tmp_path / "data" / "users" / user.username
    path.mkdir(parents=True)
    return path


def _plan(user, status="active", pricing_id=PRO):
    return PlanSubscription.objects.create(
        user=user,
        provider_subscription_id=f"sub_{status}_{pricing_id}",
        pricing_id=pricing_id,
        status=status,
    )


def _holds(root, gigabytes):
    """A file of that size which takes no room on the disk."""
    with (root / "data.bin").open("wb") as f:
        f.truncate(gigabytes * gate.GIB)


def _limit(user) -> int:
    return gate.effective_quotas(user)["storage"]["total_gb"]


def _pro_gb() -> int:
    return int(catalog.plan_terms(PRO).included_storage_gb)


def test_the_pro_plan_includes_more_than_the_free_one():
    # Arrange
    free = free_storage_gb()
    # Act
    pro = _pro_gb()
    # Assert
    assert (free, pro) == (FREE_GB, 32)


@pytest.mark.parametrize("status", ["trialing", "active", "past_due"])
@pytest.mark.parametrize("pricing_id", ["subscription-student", PRO])
def test_a_paid_plan_sets_the_limit(user, status, pricing_id):
    # Arrange
    _plan(user, status, pricing_id)
    # Act
    limit = _limit(user)
    # Assert
    assert limit == int(catalog.plan_terms(pricing_id).included_storage_gb)


@pytest.mark.parametrize("status", ["incomplete", "canceled", "unpaid"])
def test_a_plan_that_was_not_paid_or_has_ended_does_not(user, status):
    # Arrange
    _plan(user, status)
    # Act
    limit = _limit(user)
    # Assert
    assert limit == FREE_GB


def test_an_unknown_plan_leaves_the_free_limit(user):
    # Arrange
    _plan(user, pricing_id="subscription-of-another-time")
    # Act
    limit = _limit(user)
    # Assert
    assert limit == FREE_GB


def test_without_a_plan_the_limit_is_the_free_one(user):
    # Arrange
    # Act
    limit = _limit(user)
    # Assert
    assert limit == FREE_GB


def test_an_exception_for_one_person_goes_before_the_plan(user):
    # Arrange
    _plan(user)
    UserQuota.objects.create(user=user, storage_total_gb=50)
    # Act
    limit = _limit(user)
    # Assert
    assert limit == 50


def test_another_exception_leaves_the_plan_s_storage(user):
    # Arrange
    _plan(user)
    UserQuota.objects.create(user=user, max_projects=3)
    # Act
    limit = _limit(user)
    # Assert
    assert limit == _pro_gb()


def test_the_plan_of_one_person_is_not_another_s(user, django_user_model):
    # Arrange
    _plan(user)
    _limit(user)
    other = django_user_model.objects.create_user("somebodyelse")
    # Act
    limit = _limit(other)
    # Assert
    assert limit == FREE_GB


def test_a_pro_account_may_write_past_the_free_limit(user, root):
    # Arrange
    _plan(user)
    _holds(root, FREE_GB + 1)
    # Act
    refused = gate.check_storage_quota(user, incoming_sizes=[1_000])
    # Assert
    assert refused is None


def test_a_pro_account_stops_at_its_own_limit(user, root):
    # Arrange
    _plan(user)
    _holds(root, _pro_gb())
    # Act
    call = lambda: gate.check_storage_quota(user, incoming_sizes=[1])  # noqa: E731
    # Assert
    with pytest.raises(gate.Refused, match=f"your {_pro_gb()} GB storage quota"):
        call()


def test_after_the_plan_s_end_nothing_can_be_added(user, root):
    # Arrange
    plan = _plan(user)
    _holds(root, FREE_GB + 1)
    plan.status = "canceled"
    plan.save()
    # Act
    call = lambda: gate.check_storage_quota(user, incoming_sizes=[1])  # noqa: E731
    # Assert
    with pytest.raises(gate.Refused, match="Nothing is deleted automatically"):
        call()


def test_the_pages_say_the_limit_that_is_enforced(user):
    # Arrange
    _plan(user)
    # Act
    facts = plan_facts(user)
    # Assert
    assert facts.storage_gb == _limit(user)


def test_the_free_plan_is_described_with_its_own_storage_to_a_pro_account(user):
    # Arrange
    _plan(user)
    # Act
    facts = plan_facts(user)
    # Assert
    assert facts.free.storage_gb == FREE_GB


def test_the_banner_names_the_plan_s_storage_while_a_grace_lasts(user, root):
    # Arrange
    from apps.infra.spend_app.context_processors import spend_banner

    _plan(user)
    UserQuota.objects.create(
        user=user,
        storage_grandfathered_gb=60,
        storage_grace_until=timezone.now() + timedelta(days=10),
    )
    request = RequestFactory().get("/")
    request.user = user
    # Act
    banner = spend_banner(request)["storage_banner"]
    # Assert
    assert (banner["plan_gb"], banner["grandfathered_gb"]) == (_pro_gb(), 60)
