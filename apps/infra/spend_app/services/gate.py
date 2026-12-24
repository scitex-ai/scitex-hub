"""The enforcement entry point every billable launch path calls.

Two kinds of refusal, one exception type:

* SPEND — the account's standing or its monthly cap (:mod:`.policy`).
* QUOTA — the per-user limits in ``config/settings/quotas.py`` overridden by
  ``console_app.UserQuota``. These existed before spend controls but nothing
  ever checked them.

Call sites use :func:`require_billable` (spend + the relevant quota) and turn a
:class:`Refused` into their own transport: a JSON 402/403, a terminal line, a
Django message. :func:`refusal_payload` gives them one shape to send.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import catalog, policy, usage
from .policy import Action, CapLevel, Standing

logger = logging.getLogger("scitex")

SECONDS_PER_HOUR = 3_600
GIB = 1_073_741_824


class Refused(Exception):
    """A billable action was refused. ``str()`` is the user-facing message."""

    def __init__(
        self, code: str, message: str, *, http_status: int = 402, link: str = ""
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.link = link


@dataclass(frozen=True)
class AccountStatus:
    standing: Standing
    terms: catalog.PlanTerms
    cap_usd: Decimal
    cap_is_default: bool
    snapshot: usage.UsageSnapshot
    level: CapLevel
    percent: int
    reached_at: datetime | None
    mode: str

    @property
    def spend_usd(self) -> Decimal:
        return self.snapshot.total_usd

    @property
    def can_raise_cap(self) -> bool:
        """Whether this plan sells usage on top of its credit (Free does not)."""
        return self.terms.max_cap_usd > 0

    def storage_costs(self, adds_bytes: int = 0) -> bool:
        """Whether the files, with ``adds_bytes`` more, exceed the included storage."""
        held = self.snapshot.storage_bytes + max(0, int(adds_bytes))
        return Decimal(held) / GIB > self.terms.included_storage_gb


def spend_settings_url() -> str:
    try:
        return reverse("spend_app:settings")
    except NoReverseMatch:  # pragma: no cover - urls not mounted
        return "/accounts/settings/spend/"


def billing_url() -> str:
    try:
        return reverse("accounts_app:billing")
    except NoReverseMatch:  # pragma: no cover
        return "/accounts/settings/billing/"


def mode_for(user) -> str:
    """``enforce`` or ``shadow`` for this account.

    The site's own administrators are never stopped: their usage is counted and
    logged as everybody's, but nobody could look after the site from an account
    that its own limits have closed.
    """
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return "shadow"
    return settings.SPEND_CONTROLS["mode"]


def standing_for(user) -> Standing:
    from ..models import BillingAccountState

    row = BillingAccountState.objects.filter(user=user).only("state").first()
    return Standing(row.state) if row is not None else Standing.GOOD


def effective_cap(
    user, *, pricing_id: str | None = None
) -> tuple[Decimal, bool, catalog.PlanTerms]:
    """(cap, is_plan_default, plan terms). A stored cap above a (lowered) plan
    maximum is clamped to the maximum rather than honoured.

    ``pricing_id`` names the plan explicitly (closing the last period of a plan
    that has just ended); by default it is the account's current plan.
    """
    from ..models import SpendControl

    terms = catalog.plan_terms(pricing_id or catalog.plan_id_for(user))
    row = SpendControl.objects.filter(user=user).first()
    if row is None or row.monthly_cap_usd is None:
        return terms.default_cap_usd, True, terms
    return min(Decimal(row.monthly_cap_usd), terms.max_cap_usd), False, terms


def account_status(user, *, fresh: bool = False, source=None) -> AccountStatus:
    from ..models import SpendAlert

    cap, is_default, terms = effective_cap(user)
    snap = usage.current_snapshot(user, fresh=fresh, source=source)
    level = policy.cap_level(snap.total_usd, cap)
    reached = (
        SpendAlert.objects.filter(user=user, period=snap.period, threshold=100)
        .values_list("created_at", flat=True)
        .first()
    )
    return AccountStatus(
        standing=standing_for(user),
        terms=terms,
        cap_usd=cap,
        cap_is_default=is_default,
        snapshot=snap,
        level=level,
        percent=policy.percent_used(snap.total_usd, cap),
        reached_at=reached,
        mode=mode_for(user),
    )


def starts_again() -> datetime:
    """When the month's limits begin anew: the first of next month, 00:00 UTC."""
    return usage.period_bounds()[2]


def message_for(code: str, status: AccountStatus | None = None) -> str:
    """Why, until when and what to do: for a person and for an AI alike."""
    if code in ("spend_cap_reached", "storage_read_only"):
        facts = {
            "on": f"{starts_again():%Y-%m-%d}",
            "url": spend_settings_url(),
            "cap": f"{status.cap_usd:.2f}" if status else "",
            "credit": f"{status.terms.included_compute_credit_usd:.2f}"
            if status
            else "",
            "gb": f"{status.terms.included_storage_gb:g}" if status else "",
        }
        paid = status is None or status.can_raise_cap
        if code == "storage_read_only":
            text = (
                _(
                    "Your files take more than the %(gb)s GB of your plan, and your "
                    "monthly spending cap of $%(cap)s is reached, so nothing can be "
                    "added now. You can read, download and delete files. Raise the cap "
                    "in Settings > Spend controls to add more: %(url)s"
                )
                if paid
                else _(
                    "Your files take more than the %(gb)s GB of the free plan, so "
                    "nothing can be added now. You can read, download and delete "
                    "files. Your usage is in Settings > Spend controls: %(url)s"
                )
            )
        else:
            text = (
                _(
                    "Your included credit is used up and your monthly spending cap of "
                    "$%(cap)s is reached, so new sessions and runs have to wait. They "
                    "start again on %(on)s (UTC), or at once when you raise the cap in "
                    "Settings > Spend controls: %(url)s. Your files stay, and you can "
                    "go on editing them."
                )
                if paid
                else _(
                    "The free computing time of this month ($%(credit)s) is used up, so "
                    "new sessions and runs have to wait. They start again on %(on)s "
                    "(UTC). Your files stay, and you can go on editing them. Your usage "
                    "is in Settings > Spend controls: %(url)s"
                )
            )
        return text % facts
    if code == "account_restricted":
        return _(
            "Your account is restricted because a payment did not go through. Your "
            "data is kept and readable; new compute and uploads resume once the "
            "payment is settled: %(url)s"
        ) % {"url": billing_url()}
    return _("This action is not available on your account right now.")


def has_account(user) -> bool:
    """Whether ``user`` is a stored, signed-in account spend controls apply to.

    Anonymous visitors (and a request no auth middleware has populated) have
    nothing to bill; the view's own access check decides for them, and an
    unsaved user object has no rows to read. Both are allowed through here
    rather than raising, so the gate never replaces a view's 401/403.
    """
    return bool(getattr(user, "is_authenticated", False)) and (
        getattr(user, "pk", None) is not None
    )


def check(
    user,
    action: Action,
    *,
    status: AccountStatus | None = None,
    adds_bytes: int = 0,
) -> policy.Decision:
    if not has_account(user):
        return policy.ALLOW
    status = status or account_status(user)
    decision = policy.decide(
        status.standing,
        status.level,
        action,
        mode=status.mode,
        storage_costs=status.storage_costs(adds_bytes),
    )
    if decision.shadowed:
        logger.warning(
            "spend[shadow]: would refuse %s for user %s (%s)",
            action.value,
            user.pk,
            decision.code,
        )
    return decision


def require(user, action: Action, *, adds_bytes: int = 0) -> AccountStatus | None:
    """Raise :class:`Refused` if the account may not take ``action`` now."""
    if not has_account(user):
        return None
    status = account_status(user)
    decision = check(user, action, status=status, adds_bytes=adds_bytes)
    if decision.refused:
        link = (
            billing_url()
            if decision.code.startswith("account_")
            else spend_settings_url()
        )
        raise Refused(decision.code, message_for(decision.code, status), link=link)
    return status


# ---------------------------------------------------------------------------
# Quotas (config/settings/quotas.py + console_app.UserQuota)
# ---------------------------------------------------------------------------


def effective_quotas(user) -> dict:
    from config.settings.quotas import get_user_quotas

    return get_user_quotas(user)


def _quota_refusal(message: str) -> Refused:
    return Refused(
        "quota_exceeded", message, http_status=403, link=spend_settings_url()
    )


def check_job_quota(
    user,
    *,
    cpus: int,
    memory_gb: int,
    time_limit_seconds: int,
    partition: str | None,
    status: AccountStatus | None = None,
) -> None:
    """``partition=None``: the platform, not the user, picks the partition
    (light jobs run where the isolated helper's own config says), so the
    allow-list of user-chosen partitions does not apply."""
    from apps.workspace.console_app.models import WorkloadSession

    q = effective_quotas(user)["slurm"]
    if int(cpus) > int(q["max_cpus_per_job"]):
        raise _quota_refusal(
            f"A job may use at most {q['max_cpus_per_job']} CPUs (requested {cpus})."
        )
    if int(memory_gb) > int(q["max_memory_gb_per_job"]):
        raise _quota_refusal(
            f"A job may use at most {q['max_memory_gb_per_job']} GB of memory "
            f"(requested {memory_gb} GB)."
        )
    if (
        int(time_limit_seconds) > int(q["max_runtime_hours"]) * SECONDS_PER_HOUR
    ):  # stx-allow: STX-NL001
        raise _quota_refusal(
            f"A job may run for at most {q['max_runtime_hours']} hours."
        )
    allowed = [p.strip() for p in q["allowed_partitions"] if p.strip()]
    if partition is not None and allowed and partition not in allowed:
        raise _quota_refusal(
            f"Partition {partition!r} is not available on your account "
            f"(allowed: {', '.join(allowed)})."
        )
    # A job nobody polled after it ended stays open; past its time limit it
    # cannot still be running, so it does not count against concurrency.
    now = timezone.now()
    running = sum(
        1
        for started, limit in WorkloadSession.objects.filter(
            user=user,
            workload=WorkloadSession.WORKLOAD_JOB,
            stopped_at__isnull=True,
        ).values_list("started_at", "max_seconds")
        if limit is None or started + timedelta(seconds=limit) > now
    )
    if running >= int(q["max_concurrent_jobs"]):
        raise _quota_refusal(
            f"You already have {running} job(s) running; the limit is "
            f"{q['max_concurrent_jobs']}."
        )
    check_queue_quota(user, extra=running)
    check_cpu_hours(user, status=status)


def check_queue_quota(user, *, extra: int = 0) -> None:
    """``max_queued_jobs``: background jobs waiting or running (PlatformJob
    queued/running rows, plus ``extra`` SLURM jobs the caller counted)."""
    from apps.infra.platform_app.models import PlatformJob

    limit = int(effective_quotas(user)["slurm"]["max_queued_jobs"])
    pending = (
        extra
        + PlatformJob.objects.filter(
            owner=user,
            status__in=[PlatformJob.Status.QUEUED, PlatformJob.Status.RUNNING],
        ).count()
    )
    if pending >= limit:
        raise _quota_refusal(
            f"You already have {pending} job(s) queued or running; the limit is "
            f"{limit}. Wait for one to finish."
        )


def check_cpu_hours(user, *, status: AccountStatus | None = None) -> None:
    """The monthly and daily CPU-hour caps, for every new compute start."""
    q = effective_quotas(user)["slurm"]
    status = status or account_status(user)
    monthly = Decimal(q["max_cpu_hours_monthly"])
    if status.snapshot.cpu_hours >= monthly:
        raise _quota_refusal(
            f"You have used {status.snapshot.cpu_hours:.1f} of your "
            f"{monthly} CPU-hours this month."
        )
    daily = Decimal(q["max_cpu_hours_daily"])
    today = usage.cpu_hours_today(user)
    if today >= daily:
        raise _quota_refusal(
            f"You have used {today:.1f} of your {daily} CPU-hours today; "
            "new compute resumes tomorrow (UTC)."
        )


def storage_quota_message(used_bytes: int, total_gb: int) -> str:
    """The refusal text for a write that would grow storage past the quota."""
    used_gb = used_bytes / GIB
    if used_bytes > total_gb * GIB:
        return (
            f"Your storage is over its {total_gb} GB quota ({used_gb:.1f} GB used), "
            "so it cannot grow: you can still read, download and delete files, and "
            f"uploads resume once you are under {total_gb} GB. "
            "Nothing is deleted automatically."
        )
    return (
        f"This upload would exceed your {total_gb} GB storage quota "
        f"({used_gb:.1f} GB used). "
        "Delete files to make room; nothing is deleted automatically."
    )


def check_storage_quota(user, *, incoming_sizes: list[int]) -> None:
    """Refuse a write that would take ``user`` past the storage quota.

    An account already over its quota (a lowered default, an expired grace) is
    refused every growing write, even an empty one, and nothing else: reads
    and deletes never come through here.
    """
    q = effective_quotas(user)["storage"]
    per_file = int(q["file_upload_mb"]) * 1_048_576
    for size in incoming_sizes:
        if size > per_file:
            raise _quota_refusal(
                f"A single upload may be at most {q['file_upload_mb']} MB."
            )
    used = usage.current_snapshot(user).storage_bytes
    total_gb = int(q["total_gb"])
    if used + sum(incoming_sizes) > total_gb * GIB:
        raise _quota_refusal(storage_quota_message(used, total_gb))


def check_project_quota(user) -> None:
    from apps.infra.project_app.models import Project

    limit = int(effective_quotas(user)["project"]["max_projects"])
    if Project.objects.filter(owner=user).count() >= limit:
        raise _quota_refusal(f"You can own at most {limit} projects.")


def check_collaborator_quota(project, *, pending_invites: bool = False) -> None:
    """``max_collaborators_per_project`` of the project OWNER's quota.

    Counts members, plus pending invitations when ``pending_invites`` (the
    invite step, so a flood of invitations cannot bypass the cap).
    """
    from apps.infra.project_app.models import ProjectInvitation, ProjectMembership

    limit = int(
        effective_quotas(project.owner)["project"]["max_collaborators_per_project"]
    )
    count = ProjectMembership.objects.filter(project=project).count()
    if pending_invites:
        count += ProjectInvitation.objects.filter(
            project=project, status="pending"
        ).count()
    if count >= limit:
        raise _quota_refusal(
            f"A project may have at most {limit} collaborators (including "
            "pending invitations)."
        )


def require_compute(user) -> AccountStatus | None:
    """New interactive compute (terminal allocation, Jupyter, a compile):
    spend standing, then the CPU-hour caps."""
    status = require(user, Action.START_COMPUTE)
    if status is not None:
        check_cpu_hours(user, status=status)
    return status


def require_job(user, *, cpus, memory_gb, time_limit_seconds, partition) -> None:
    status = require(user, Action.SUBMIT_JOB)
    if status is not None:
        check_job_quota(
            user,
            cpus=cpus,
            memory_gb=memory_gb,
            time_limit_seconds=time_limit_seconds,
            partition=partition,
            status=status,
        )


def require_storage_write(user, *, incoming_sizes: list[int] | None = None) -> None:
    require(user, Action.WRITE_STORAGE, adds_bytes=sum(incoming_sizes or []))
    if incoming_sizes is not None and has_account(user):
        check_storage_quota(user, incoming_sizes=incoming_sizes)


def require_new_project(user) -> None:
    """Every project-creation path (web page, /api/v1/hub/projects, the CLI
    route): the project-count quota, spend standing, and the storage quota —
    an account over its storage cannot grow, so it cannot add a project."""
    if not has_account(user):
        return
    check_project_quota(user)
    require_storage_write(user, incoming_sizes=[])


def refusal_payload(exc: Refused) -> dict:
    """One shape for every transport. ``starts_again``: when a monthly limit ends,
    so that a program waits until then instead of asking again and again."""
    monthly = exc.code in ("spend_cap_reached", "storage_read_only")
    return {
        **({"starts_again": starts_again().isoformat()} if monthly else {}),
        "success": False,
        "error": exc.code,
        "message": exc.message,
        "detail": exc.message,
        "raise_cap_url": exc.link,
    }


def refusal_json(exc: Refused):
    from django.http import JsonResponse

    return JsonResponse(refusal_payload(exc), status=exc.http_status)


__all__ = [
    "AccountStatus",
    "Refused",
    "account_status",
    "check",
    "check_collaborator_quota",
    "check_cpu_hours",
    "check_job_quota",
    "check_queue_quota",
    "check_project_quota",
    "check_storage_quota",
    "storage_quota_message",
    "effective_cap",
    "effective_quotas",
    "has_account",
    "message_for",
    "mode_for",
    "refusal_json",
    "refusal_payload",
    "require",
    "require_compute",
    "require_job",
    "require_new_project",
    "require_storage_write",
    "standing_for",
    "starts_again",
]
