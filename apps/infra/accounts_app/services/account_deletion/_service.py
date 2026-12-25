"""delete_user_account / retry_account_deletion."""

from __future__ import annotations

import logging
from typing import Callable, Optional

from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from apps.infra.accounts_app.models import AccountDeletion

from ._artifacts import (
    _default_gitea_client,
    _delete_sessions,
    _deprovision_store,
    _purge_gitea,
    _remove_dirs,
    _revoke_credentials,
)
from ._record import (
    ABSENT,
    OK,
    AccountDeletionIncomplete,
    AccountDeletionRefused,
    _record_step,
    _run,
)

logger = logging.getLogger(__name__)


def _release_compute(username: str):
    """Stop the user's computing environment before their files go: a running
    allocation would otherwise outlive the account under its compute uid."""
    from apps.infra.workspace_app.services.environment import release_by_username

    return OK, release_by_username(username)


def _snapshot(user: User) -> dict:
    from apps.infra.gitea_app.services.own_account import recorded_id
    from apps.infra.project_app.models import Project, ProjectStoreTenant

    return {
        "git_account_id": recorded_id(user),
        "project_ids": list(
            Project.objects.filter(owner=user).values_list("pk", flat=True)
        ),
        "store_tenant_ids": [
            str(t)
            for t in ProjectStoreTenant.objects.filter(owner=user).values_list(
                "tenant_id", flat=True
            )
        ],
        "email_domain": (user.email or "").rpartition("@")[2],
        "date_joined": user.date_joined.isoformat() if user.date_joined else None,
    }


def _forget_start_overs(project_ids: list[int]) -> tuple[str, str]:
    """What "Start over" took from the user's projects lies outside their folder."""
    from apps.infra.project_app.services.start_over import forget

    removed = sum(forget(project_id) for project_id in project_ids)
    return (OK, f"{removed} projects") if removed else (ABSENT, "nothing kept")


def _refuse_if_shared(user: User) -> None:
    from apps.infra.project_app.models import Project

    shared = Project.objects.filter(owner=user, org_owner__isnull=False).count()
    if shared:
        raise AccountDeletionRefused(
            f"@{user.username} created {shared} organization-owned project(s). "
            "Transfer them to another organization member before deleting the "
            "account; deleting it would delete the organization's projects."
        )


def _delete_database_rows(record: AccountDeletion, user: User) -> tuple[str, str]:
    from django.db.models.deletion import Collector

    with transaction.atomic():
        # The credit ledger is append-only accounting evidence (PROTECT); keep
        # it, detached from the person, and remember which account it was.
        try:
            from apps.infra.spend_app.credit_models import CreditAccount

            account_ids = list(
                CreditAccount.objects.filter(user=user).values_list("pk", flat=True)
            )
            if account_ids:
                CreditAccount.objects.filter(pk__in=account_ids).update(user=None)
                record.snapshot["detached_credit_account_ids"] = account_ids
        except ImportError:  # pragma: no cover
            pass
        collector = Collector(using="default")
        collector.collect([user])
        rows = {m._meta.label: len(objs) for m, objs in collector.data.items()}
        for qs in collector.fast_deletes:
            label = qs.model._meta.label
            rows[label] = rows.get(label, 0) + qs.count()
        record.snapshot["database_rows"] = {k: v for k, v in rows.items() if v}
        record.save(update_fields=["snapshot", "updated_at"])
        user.delete()
    return (
        OK,
        f"{sum(rows.values())} rows in {len(record.snapshot['database_rows'])} tables",
    )


def _execute(
    record: AccountDeletion,
    user: Optional[User],
    gitea_client_factory: Callable,
) -> AccountDeletion:
    record.attempts += 1
    record.status = AccountDeletion.Status.PENDING
    # What failed before is open again: the last steps run only when nothing
    # has failed, and their own old failure would keep them from ever running.
    for name in record.failed_steps():
        del record.steps[name]
    record.save(update_fields=["attempts", "status", "steps", "updated_at"])
    username, user_id = record.username, record.user_id

    if user is not None:

        def deactivate():
            user.is_active = False
            user.set_unusable_password()
            user.save(update_fields=["is_active", "password"])
            return OK, "account deactivated"

        _run(record, "deactivate", deactivate)
        # Credentials and sessions are re-checked on every attempt: a key
        # created between attempts must not survive.
        record.steps.pop("credentials", None)
        record.steps.pop("sessions", None)
        _run(
            record,
            "credentials",
            lambda: (
                OK,
                ", ".join(f"{k}={v}" for k, v in _revoke_credentials(user).items()),
            ),
        )
    _run(record, "sessions", lambda: (OK, f"{_delete_sessions(user_id)} sessions"))
    _run(record, "compute", lambda: _release_compute(username))
    _run(
        record,
        "gitea",
        lambda: _purge_gitea(
            username, gitea_client_factory, record.snapshot.get("git_account_id")
        ),
    )
    _run(
        record,
        "clew_store",
        lambda: _deprovision_store(record.snapshot.get("store_tenant_ids", [])),
    )
    _run(record, "files", lambda: _remove_dirs(username, user_id))
    _run(
        record,
        "start_overs",
        lambda: _forget_start_overs(record.snapshot.get("project_ids", [])),
    )

    if not record.failed_steps():
        if user is not None:
            _run(record, "database", lambda: _delete_database_rows(record, user))
            # Deleting the row fires signals and on_commit hooks; a directory
            # they recreated for the now-gone user must not outlive it.
            if not record.failed_steps():
                _run(record, "files_final", lambda: _remove_dirs(username, user_id))
        elif "database" not in record.steps:
            _record_step(record, "database", ABSENT, "user row already gone")

    if record.failed_steps():
        record.status = AccountDeletion.Status.FAILED
        record.save(update_fields=["status", "updated_at"])
        raise AccountDeletionIncomplete(record)
    record.status = AccountDeletion.Status.COMPLETED
    record.completed_at = timezone.now()
    record.save(update_fields=["status", "completed_at", "updated_at"])
    logger.info("Account deletion #%s (%s) completed", record.pk, username)
    return record


def delete_user_account(
    user: User,
    *,
    requested_by: Optional[User] = None,
    source: str = AccountDeletion.Source.SELF,
    gitea_client_factory: Callable = _default_gitea_client,
) -> AccountDeletion:
    """Delete ``user`` and every artifact they own; return the audit record.

    Raises :class:`AccountDeletionRefused` (nothing changed) or
    :class:`AccountDeletionIncomplete` (account revoked, some artifacts left;
    the record names them and ``purge_deleted_user`` retries).
    Calling it again for a user whose earlier deletion failed resumes that
    deletion instead of starting a second record.
    """
    _refuse_if_shared(user)
    record = (
        AccountDeletion.objects.filter(user_id=user.pk)
        .exclude(status=AccountDeletion.Status.COMPLETED)
        .first()
    )
    if record is None:
        record = AccountDeletion.objects.create(
            user_id=user.pk,
            username=user.username,
            source=source,
            requested_by_id=getattr(requested_by, "pk", None),
            requested_by_username=getattr(requested_by, "username", "") or "",
            snapshot=_snapshot(user),
        )
    return _execute(record, user, gitea_client_factory)


def retry_account_deletion(
    record: AccountDeletion,
    *,
    gitea_client_factory: Callable = _default_gitea_client,
) -> AccountDeletion:
    """Re-run the unfinished steps of ``record`` (the user row may be gone)."""
    if record.status == AccountDeletion.Status.COMPLETED:
        return record
    user = User.objects.filter(pk=record.user_id).first()
    if user is not None and user.username != record.username:
        raise AccountDeletionRefused(
            f"user #{record.user_id} is now {user.username!r}, not {record.username!r}"
        )
    if user is None and User.objects.filter(username=record.username).exists():
        raise AccountDeletionRefused(
            f"the username {record.username!r} belongs to a new account now; "
            "its files and Gitea user must not be removed by this record"
        )
    if user is not None:
        _refuse_if_shared(user)
    return _execute(record, user, gitea_client_factory)
