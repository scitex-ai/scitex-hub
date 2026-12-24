"""The border of the month's computing time, for each kind of account.

Free: USD 1 of included credit at USD 0.05 a CPU-hour is 20 CPU-hours, i.e. ten
hours of a session on 2 CPUs. Nothing can be bought on top, so the message says
when it starts again and never tells anybody to raise a cap.
"""

import logging

import pytest
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import reverse

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _enforced(settings):
    settings.SPEND_CONTROLS = {**settings.SPEND_CONTROLS, "mode": "enforce"}


def _save_text(user):
    """The answer to saving a small file."""
    from apps.infra.spend_app.decorators import storage_write

    request = RequestFactory().post(
        "/api/files/save", data=b"text", content_type="application/json"
    )
    request.user = user
    return storage_write(lambda r: HttpResponse("written"))(request)


def _refusal(user):
    from apps.infra.spend_app.services import gate

    with pytest.raises(gate.Refused) as refused:
        gate.require_compute(user)
    return refused.value


@pytest.fixture
def used(user, monkeypatch):
    """Set the USD of computing time used this month (sessions of that length would
    reach into the month before on its first days)."""
    from decimal import Decimal

    from apps.infra.spend_app.services import usage

    def _set(usd):
        monkeypatch.setattr(
            usage.ProvisionalUsageSource,
            "_compute",
            lambda self, who, start, end, rate: (Decimal(str(usd)), Decimal("1"), 1),
        )
        usage.invalidate(user)

    return _set


def test_a_free_person_runs_until_the_credit_is_used_up(user, used):
    # Arrange
    from apps.infra.spend_app.services import gate

    used("1.0000")
    # Act
    status = gate.require_compute(user)
    # Assert
    assert status.spend_usd == 0


def test_a_free_person_is_stopped_just_beyond_the_credit(user, used):
    # Arrange
    used("1.0001")
    # Act
    refused = _refusal(user)
    # Assert
    assert refused.code == "spend_cap_reached"


def test_ten_hours_of_a_session_are_free():
    # Arrange
    from decimal import Decimal

    from apps.infra.spend_app.services import catalog, usage

    now = usage.timezone.now()
    span = (now - usage.timedelta(hours=10), now, 2, 4)
    # Act
    usd, _hours = usage._charge(span, catalog.rates())
    # Assert
    assert usd == Decimal(
        catalog.plan_terms("subscription-free").included_compute_credit_usd
    )


def test_the_free_message_names_the_day_it_starts_again(user, used):
    # Arrange
    from apps.infra.spend_app.services import gate

    used("1.5")
    # Act
    refused = _refusal(user)
    # Assert
    assert f"{gate.starts_again():%Y-%m-%d}" in refused.message


def test_the_free_message_does_not_ask_for_a_higher_cap(user, used):
    # Arrange
    used("1.5")
    # Act
    refused = _refusal(user)
    # Assert
    assert "aise" not in refused.message


def test_the_paid_message_offers_the_higher_cap(user, used, cap, subscription):
    # Arrange
    cap("5")
    used("15.0001")  # 10 included, 5 on top
    # Act
    refused = _refusal(user)
    # Assert
    assert "raise the cap" in refused.message


def test_a_paid_person_runs_until_credit_and_cap_are_used_up(
    user, used, cap, subscription
):
    # Arrange
    from apps.infra.spend_app.services import gate

    cap("5")
    used("14.9999")
    # Act
    status = gate.require_compute(user)
    # Assert
    assert status.percent == 100


def test_the_message_is_japanese_for_a_japanese_reader(user, used):
    # Arrange
    from django.utils import translation

    used("1.5")
    # Act
    with translation.override("ja"):
        refused = _refusal(user)
    # Assert
    assert "今月の無料の計算時間" in refused.message


def test_a_program_reads_when_it_starts_again(user, used):
    # Arrange
    from apps.infra.spend_app.services import gate

    used("1.5")
    # Act
    payload = gate.refusal_payload(_refusal(user))
    # Assert
    assert payload["starts_again"] == gate.starts_again().isoformat()


def test_text_can_still_be_saved_when_the_computing_time_is_used_up(user, used):
    # Arrange
    used("1.5")
    # Act
    response = _save_text(user)
    # Assert
    assert response.status_code == 200


def test_a_restricted_account_cannot_save(user, used):
    # Arrange
    from apps.infra.spend_app.models import BillingAccountState

    used("0")
    BillingAccountState.objects.create(user=user, state="restricted")
    # Act
    response = _save_text(user)
    # Assert
    assert response.status_code == 402


def test_an_administrator_of_the_site_is_not_stopped(user, used):
    # Arrange
    from apps.infra.spend_app.services import gate

    user.is_staff = True
    user.save()
    used("50")
    # Act
    status = gate.require_compute(user)
    # Assert
    assert status.mode == "shadow"


def test_shadow_is_the_way_back(user, used, settings):
    # Arrange
    from apps.infra.spend_app.services import gate

    settings.SPEND_CONTROLS = {**settings.SPEND_CONTROLS, "mode": "shadow"}
    used("50")
    # Act
    status = gate.require_compute(user)
    # Assert
    assert int(status.level) == 100


def test_shadow_writes_down_whom_it_would_have_stopped(user, used, settings, caplog):
    # Arrange
    from apps.infra.spend_app.services import gate

    settings.SPEND_CONTROLS = {**settings.SPEND_CONTROLS, "mode": "shadow"}
    used("50")
    logging.getLogger("scitex").addHandler(caplog.handler)
    # Act
    gate.require_compute(user)
    logging.getLogger("scitex").removeHandler(caplog.handler)
    # Assert
    assert "would refuse start_compute" in caplog.text


def test_the_usage_page_tells_a_free_person_when_it_starts_again(client, user, used):
    # Arrange
    used("1.5")
    client.force_login(user)
    # Act
    page = client.get(reverse("spend_app:settings"), HTTP_ACCEPT_LANGUAGE="en")
    # Assert
    assert "start again on the first of next month" in page.content.decode()


def test_the_mail_to_a_free_person_does_not_speak_of_a_cap(user, used):
    # Arrange
    from apps.infra.spend_app.services import gate, notify

    used("1.5")
    # Act
    subject, body = notify._alert_text(100, gate.account_status(user))
    # Assert
    assert "cap" not in subject + body
