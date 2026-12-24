"""What a fault on our side ended costs nothing: one test per case.

Real ledger, real launch rows, and compile jobs written by the compile
service's own spool functions.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.infra.hub_api import _faults
from apps.infra.spend_app.credits import give_back, ledger, meter
from apps.infra.spend_app.credits import rates as credit_rates
from apps.infra.spend_app.services import catalog, usage
from apps.workspace.console_app.models import WorkloadSession
from apps.workspace.console_app.services.light_jobs import (
    LABEL,
    LOST_GRACE,
    HubLightJobRunner,
)

pytestmark = pytest.mark.django_db

COMPILE = "writer.compiles.create"
FEE = Decimal("0.10")
START = Decimal("5.00")


@pytest.fixture(autouse=True)
def _priced(settings, user):
    settings.CREDITS = {
        "free_monthly_grant_usd": "0",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {COMPILE: str(FEE)},
        "purchases_enabled": False,
        "packs": [],
    }
    ledger.purchase(user, START, idempotency_key="start")


def _call(user, status, **event):
    """The meter's event of one API call that ran for an hour."""
    return meter.record_event(
        {
            "request_id": f"r-{status}-{len(event)}",
            "operation_id": "stats.tests.run",
            "status": status,
            "payer": "caller",
            "user_id": user.pk,
            "token_id": "scitex_abc",
            "cpu_seconds": 3600,
            **event,
        }
    )


def _spent(user) -> Decimal:
    return START - ledger.balance(user).total_usd


# --- a call --------------------------------------------------------------


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_a_call_that_failed_on_our_side_is_booked_at_zero(user, status):
    # Arrange
    # Act
    entry = _call(user, status)
    # Assert
    assert (_spent(user), entry.rated_usd, entry.detail["fault"]) == (0, 0, "server")


def test_a_call_that_worked_is_still_booked(user):
    # Arrange
    # Act
    _call(user, 200)
    # Assert
    assert _spent(user) == catalog.rates().cpu_unit_hour_usd


def test_the_seconds_of_a_free_call_stay_readable():
    # Arrange
    event = {"cpu_seconds": 12, "status": 500}
    # Act
    usd, breakdown = credit_rates.free_of_charge(credit_rates.price_event(event)[1])
    # Assert
    assert (usd, breakdown["compute_seconds"], breakdown["compute_usd"]) == (
        0,
        "12",
        "0",
    )


# --- a compute job -------------------------------------------------------


def _job(user, minutes_ago=20):
    from apps.workspace.console_app.services.slurm.tags import NO_PROJECT, SlurmTags
    from apps.workspace.console_app.services.workload_sessions import begin_workload

    row = begin_workload(
        user_id=user.pk,
        tags=SlurmTags.for_project(NO_PROJECT),
        workload=WorkloadSession.WORKLOAD_JOB,
        extra_tags={"scitex.job_state": "running", "scitex.token": "scitex_abc"},
        max_seconds=300,
        label=LABEL,
    )
    row.started_at = timezone.now() - timedelta(minutes=minutes_ago)
    row.save(update_fields=["started_at"])
    return row


class _Helper:
    """The root helper's answer about a job, as ``HubLightJobRunner`` reads it."""

    def __init__(self, state, scheduler_state):
        self.answer = {
            "state": state,
            "scheduler_state": scheduler_state,
            "exit_code": 1,
            "elapsed_s": 300,
            "cpu_s": 300.0,
        }

    def job_status(self, _session_id):
        return self.answer


def _counted(user) -> Decimal:
    now = timezone.now()
    since = now - timedelta(days=1)
    return usage.ProvisionalUsageSource()._compute(user, since, now, catalog.rates())[0]


def test_a_lost_job_costs_nothing(user):
    # Arrange: past its time limit and the grace, and no record of its end
    row = _job(user, minutes_ago=6 + LOST_GRACE.total_seconds() / 60)
    # Act
    HubLightJobRunner._finish_if_overdue(row)
    # Assert
    assert (row.stop_reason, _spent(user), _counted(user)) == ("lost", 0, 0)


@pytest.mark.parametrize("ended", ["NODE_FAIL", "BOOT_FAIL", "PREEMPTED"])
def test_a_job_whose_node_failed_costs_nothing(settings, user, ended):
    # Arrange
    settings.SCITEX_HUB_LIGHT_JOBS_ENABLED = "true"
    row = _job(user)
    row.scheduler_job_id = "42"
    # Act
    HubLightJobRunner(_Helper("failed", ended))._refresh(row)
    # Assert
    assert (row.stopped_at is not None, _spent(user), _counted(user)) == (True, 0, 0)


def test_a_job_that_failed_by_its_own_code_is_still_paid(settings, user):
    # Arrange
    settings.SCITEX_HUB_LIGHT_JOBS_ENABLED = "true"
    row = _job(user)
    row.scheduler_job_id = "42"
    # Act
    HubLightJobRunner(_Helper("failed", "FAILED"))._refresh(row)
    # Assert
    assert (_spent(user) > 0, _counted(user) > 0) == (True, True)


# --- an accepted PDF compile ---------------------------------------------


@pytest.fixture(name="spool")
def _spool(settings, tmp_path):
    from scitex_writer._rest import _pool

    settings.SCITEX_WRITER_COMPILE_SPOOL = str(tmp_path)
    for pool in _pool.POOLS:
        for stage in ("queued", "running", "done"):
            (tmp_path / pool / stage).mkdir(parents=True)
    return tmp_path


def _compile(spool, job_id, *, code=None, status=500, token="scitex_abc"):
    """A finished compile job of the key ``token``; with ``code`` it failed."""
    from scitex_writer._rest import _pool

    now = _pool.iso(_pool.utcnow())
    record = {
        "id": job_id,
        "owner": hashlib.sha256(f"token:{token}".encode()).hexdigest(),
        "pool": "member",
        "state": "failed" if code else "succeeded",
        "created_at": now,
        "error": {"code": code, "status": status, "detail": "x"} if code else None,
    }
    folder = spool / "member" / "done" / job_id
    folder.mkdir()
    _pool.write_json(folder / "job.json", record)
    return record


def _accepted(user, number=1):
    return _call(
        user, 202, operation_id=COMPILE, cpu_seconds=0, request_id=f"c{number}"
    )


JOB = "j" * 32


@pytest.mark.parametrize(
    "code, status, spent",
    [
        ("writer.internal_error", 500, Decimal("0")),  # the worker was gone
        ("writer.compile_unavailable", 503, Decimal("0")),  # turned off meanwhile
        ("writer.compile_failed", 422, FEE),  # the manuscript does not compile
        (None, 0, FEE),  # a PDF
    ],
)
def test_the_price_of_a_compile_comes_back_only_for_our_fault(
    user, spool, code, status, spent
):
    # Arrange
    _accepted(user)
    _compile(spool, JOB, code=code, status=status)
    # Act
    give_back.settle_all()
    # Assert
    assert _spent(user) == spent


def test_a_compile_is_given_back_once_and_leaves_no_overage(user, spool):
    # Arrange
    _accepted(user, 1)
    _accepted(user, 2)
    _compile(spool, JOB, code="writer.internal_error")
    # Act
    done = [give_back.settle_compile(JOB), give_back.settle_all()]
    # Assert
    assert (done, _spent(user), ledger.overage_usd(user)) == ([True, 0], FEE, 0)


def test_the_ledger_stays_whole_after_giving_back(user, spool):
    # Arrange
    _accepted(user)
    _compile(spool, JOB, code="writer.internal_error")
    # Act
    give_back.settle_all()
    # Assert
    assert ledger.verify_account(ledger.account_for(user)) == []


def test_nobody_gets_the_price_of_another_key(user, spool):
    # Arrange
    _accepted(user)
    _compile(spool, JOB, code="writer.internal_error", token="scitex_other")
    # Act
    settled = give_back.settle_all()
    # Assert
    assert (settled, _spent(user)) == (0, FEE)


def test_only_a_finished_and_kept_job_is_found(spool):
    # Arrange
    from apps.workspace.writer_app.services.compiler import finished_api_compiles

    _compile(spool, JOB, code="writer.internal_error")
    (spool / "member" / "running" / ("r" * 32)).mkdir()
    asked = ("", JOB, "r" * 32, "../" + JOB, "*")
    # Act
    found = [[job["id"] for job in finished_api_compiles(name)] for name in asked]
    # Assert
    assert found == [[JOB], [JOB], [], [], []]


# --- the answer says what the ledger holds -------------------------------


@pytest.mark.parametrize(
    "limit, code",
    [
        ("wall_seconds", "writer.time_limit_reached"),
        ("cpu_seconds", "writer.time_limit_reached"),
        ("max_pages", "writer.document_too_large"),
        ("max_pdf_bytes", "writer.document_too_large"),
    ],
)
def test_a_compile_over_a_limit_names_the_cause_and_the_price(user, spool, limit, code):
    # Arrange
    _accepted(user)
    record = _compile(spool, JOB, code="writer.limits_exceeded", status=422)
    job = {**record, "error": {**record["error"], "limit": limit}}
    # Act
    error = _faults.finished({"data": job}, "writer")["data"]["error"]
    # Assert
    assert (error["code"], error["charged"], error["charged_usd"]) == (
        code,
        True,
        "0.1",
    )


def test_a_compile_we_ended_says_that_it_cost_nothing(user, spool):
    # Arrange
    _accepted(user)
    record = _compile(spool, JOB, code="writer.internal_error")
    # Act
    error = _faults.finished({"data": record}, "writer")["data"]["error"]
    # Assert
    assert (error["fault"], error["charged"], _spent(user)) == ("server", False, 0)


@pytest.mark.parametrize(
    "state, scheduler_state, fault, charged",
    [
        ("timeout", "TIMEOUT", "caller", True),
        ("failed", "NODE_FAIL", "server", False),
    ],
)
def test_a_job_that_was_ended_says_why_and_what_it_cost(
    settings, user, state, scheduler_state, fault, charged
):
    # Arrange
    settings.SCITEX_HUB_LIGHT_JOBS_ENABLED = "true"
    row = _job(user)
    row.scheduler_job_id = "42"
    HubLightJobRunner(_Helper(state, scheduler_state))._refresh(row)
    job = {"id": str(row.session_id), "state": "failed"}
    # Act
    told = _faults.finished({"data": job}, "compute")["data"]
    # Assert
    assert (told["error"]["fault"], told["error"]["charged"], told["charged"]) == (
        fault,
        charged,
        charged,
    )


def test_a_job_that_worked_says_what_it_cost(settings, user):
    # Arrange
    settings.SCITEX_HUB_LIGHT_JOBS_ENABLED = "true"
    row = _job(user)
    row.scheduler_job_id = "42"
    HubLightJobRunner(_Helper("completed", "COMPLETED"))._refresh(row)
    job = {"id": str(row.session_id), "state": "succeeded"}
    # Act
    told = _faults.finished({"data": job}, "compute")["data"]
    # Assert
    assert (Decimal(told["charged_usd"]), "error" in told) == (_spent(user), False)
