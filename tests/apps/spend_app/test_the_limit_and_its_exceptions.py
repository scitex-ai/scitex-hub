"""Warnings before the monthly limit, accounts it never stops, and lost ends."""

import logging
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _enforced(settings):
    settings.SPEND_CONTROLS = {
        **settings.SPEND_CONTROLS,
        "mode": "enforce",
        "never_stopped": frozenset(),
    }


@pytest.fixture
def used(user):
    """Make sessions that cost this many USD this month: so many CPUs that they
    took seconds, which also fits into the first minute of a month."""
    from apps.infra.spend_app.services import catalog, usage
    from apps.workspace.console_app.models import WorkloadSession

    cpus = 30_000

    def _set(usd):
        hours = Decimal(str(usd)) / catalog.rates().cpu_unit_hour_usd / cpus
        now = timezone.now()
        WorkloadSession.objects.create(
            user=user,
            workload="job",
            host="test-host",
            cpus=cpus,
            memory_gb=4,
            started_at=now - timedelta(hours=float(hours)),
            stopped_at=now,
        )
        usage.invalidate(user)

    return _set


@pytest.fixture
def named(settings):
    """Set the accounts that are counted and never stopped."""

    def _set(*names):
        settings.SPEND_CONTROLS = {
            **settings.SPEND_CONTROLS,
            "never_stopped": frozenset(names),
        }

    return _set


# --- warnings on the free part ----------------------------------------------


@pytest.mark.parametrize(
    "usd, level",
    [("0.4999", 0), ("0.50", 50), ("0.80", 80), ("1.00", 80), ("1.01", 100)],
)
def test_a_free_person_is_warned_on_the_way(user, used, usd, level):
    # Arrange
    from apps.infra.spend_app.services import gate

    used(usd)
    # Act
    status = gate.account_status(user)
    # Assert
    assert int(status.level) == level


def test_the_warning_mail_speaks_of_the_free_time(user, used):
    # Arrange
    from apps.infra.spend_app.services import gate, notify

    used("0.85")
    # Act
    _subject, body = notify._alert_text(80, gate.account_status(user))
    # Assert
    assert "85% of this month's free computing time ($0.85 of $1.00)" in body


@pytest.mark.parametrize("usd, kind", [("0.85", "cap80"), ("1.5", "cap100")])
def test_the_banner_on_every_page_knows_the_free_plan(user, used, rf, usd, kind):
    # Arrange
    from apps.infra.spend_app.context_processors import spend_banner
    from apps.infra.spend_app.services import gate, notify

    used(usd)
    notify.evaluate_alerts(user, gate.account_status(user))
    request = rf.get("/")
    request.user = user
    # Act
    banner = spend_banner(request)["spend_banner"]
    # Assert
    assert (banner["kind"], banner["free"]) == (kind, True)


# --- accounts that are counted and never stopped -----------------------------


def test_a_named_account_is_counted_and_not_stopped(user, used, named):
    # Arrange
    from apps.infra.spend_app.services import gate

    named(user.username)
    used("50")
    # Act
    status = gate.require(user, gate.Action.START_COMPUTE)
    # Assert
    assert (status.exempt, int(status.level), status.used_usd) == (True, 100, 50)


@pytest.mark.parametrize("name", ["somebody-else", "SPENDER", "spend", "spender2"])
def test_a_name_counts_only_when_it_is_exactly_the_same(user, used, named, name):
    # Arrange
    from apps.infra.spend_app.services import gate

    named(name)
    used("50")
    # Act
    call = lambda: gate.require(user, gate.Action.START_COMPUTE)  # noqa: E731
    # Assert
    with pytest.raises(gate.Refused):
        call()


def test_no_name_is_set_by_default():
    # Arrange
    from config.settings.settings_commerce import _account_names

    raw = ""
    # Act
    names = _account_names(raw)
    # Assert
    assert names == frozenset()


def test_the_names_are_separated_by_commas():
    # Arrange
    from config.settings.settings_commerce import _account_names

    raw = "one, Two ,,three"
    # Act
    names = _account_names(raw)
    # Assert
    assert names == {"one", "Two", "three"}


def test_a_named_account_keeps_the_same_quotas(user, named):
    # Arrange
    from apps.infra.spend_app.services import gate

    before = gate.effective_quotas(user)
    named(user.username)
    # Act
    after = gate.effective_quotas(user)
    # Assert
    assert after == before


def test_a_name_nobody_has_is_logged_once(user, used, named):
    # Arrange
    from apps.infra.spend_app.services import gate, never_stopped

    named("nobody-of-this-name")
    never_stopped.log_unknown_names.cache_clear()
    used("0")
    said = []
    listener = logging.Handler()
    listener.emit = lambda record: said.append(record.getMessage())
    logging.getLogger("scitex").addHandler(listener)
    # Act
    gate.require(user, gate.Action.START_COMPUTE)
    gate.require(user, gate.Action.START_COMPUTE)
    logging.getLogger("scitex").removeHandler(listener)
    # Assert
    assert [line for line in said if "nobody-of-this-name" in line] == [
        "SCITEX_HUB_SPEND_NEVER_STOPPED_ACCOUNTS: "
        "no account is named 'nobody-of-this-name'"
    ]


def test_the_page_of_a_named_account_says_so(client, user, used, named):
    # Arrange
    named(user.username)
    used("50")
    client.force_login(user)
    # Act
    page = client.get(reverse("spend_app:settings"))
    # Assert
    assert b"data-spend-exempt" in page.content


def test_the_mail_to_a_named_account_says_nothing_is_paused(user, used, named):
    # Arrange
    from apps.infra.spend_app.services import gate, notify

    named(user.username)
    used("50")
    # Act
    _subject, body = notify._alert_text(100, gate.account_status(user))
    # Assert
    assert "Nothing is paused" in body


# --- what has no recorded end ------------------------------------------------


def _hours(row):
    from apps.infra.spend_app.services import usage

    now = timezone.now()
    start, end, _cpus, _memory = usage._billed_span(row, now - timedelta(days=9), now)
    return (end - start) / timedelta(hours=1)


def test_a_service_counts_until_its_last_sign_of_life(user):
    # Arrange
    from apps.infra.project_app.models import Project
    from apps.workspace.console_app.models import ProjectService, WorkloadSession

    Project.objects.bulk_create([Project(name="tides", slug="tides", owner=user)])
    now = timezone.now()
    service = ProjectService.objects.create(
        project=Project.objects.get(slug="tides"),
        user=user,
        service_type="custom",
        port=20_001,
        last_accessed=now - timedelta(hours=70),
    )
    row = WorkloadSession.objects.create(
        user=user,
        workload="service",
        scheduler=WorkloadSession.SCHEDULER_LOCAL,
        scheduler_job_id=str(service.service_id),
        host="test-host",
        started_at=now - timedelta(hours=72),
    )
    # Act
    hours = _hours(row)
    # Assert
    assert hours == 2


def test_a_job_without_a_time_limit_counts_no_longer_than_a_job_may_run(user):
    # Arrange
    from apps.workspace.console_app.models import WorkloadSession
    from config.settings.quotas import SLURM_QUOTAS

    row = WorkloadSession.objects.create(
        user=user,
        workload="job",
        host="test-host",
        started_at=timezone.now() - timedelta(days=5),
    )
    # Act
    hours = _hours(row)
    # Assert
    assert hours == SLURM_QUOTAS["max_runtime_hours"]


# --- the hint fits who is stopped --------------------------------------------


@pytest.mark.parametrize(
    "code, can_raise, words",
    [
        ("spend_cap_reached", False, "Runs start again on"),
        ("spend_cap_reached", True, "can raise the monthly cap"),
        ("account_restricted", True, "can settle the payment"),
    ],
)
def test_the_hint_about_somebody_else_s_plan(
    user, django_user_model, code, can_raise, words
):
    # Arrange
    from apps.infra.spend_app.services import gate
    from apps.workspace.console_app.services import workspace_owner

    caller = django_user_model.objects.create_user("caller")
    refused = gate.Refused(code, "no", can_raise_cap=can_raise)
    # Act
    failure = workspace_owner.payer_refused(
        workspace_owner.Owner.of_user(user), caller, refused
    )
    # Assert
    assert words in failure.fix
