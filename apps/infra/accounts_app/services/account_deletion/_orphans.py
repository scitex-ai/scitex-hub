"""Artifacts of users deleted before the deletion service existed."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Optional

from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone

from apps.infra.accounts_app.models import AccountDeletion

from ._artifacts import (
    _default_gitea_client,
    _deprovision_store,
    _purge_gitea,
    _remove_paths,
)
from ._record import (
    AccountDeletionIncomplete,
    AccountDeletionRefused,
    _run,
)

logger = logging.getLogger(__name__)


def _dir_size(path: Path) -> int:
    total = 0
    for child in path.rglob("*"):
        try:
            if child.is_file() and not child.is_symlink():
                total += child.stat().st_size
        except OSError:
            continue
    return total


def find_orphans(
    *, gitea_client_factory: Optional[Callable] = _default_gitea_client
) -> dict:
    """Per-user artifacts whose user no longer exists. Read-only.

    Returns ``{"user_dirs": {username: [paths]}, "id_dirs": {user_id: [paths]},
    "gitea": [logins], "gitea_unattributed": int, "store_tenants": [ids],
    "errors": {source: message}}``.

    A Gitea account is attributed to a deleted hub user (and therefore
    purgeable) only with evidence that the hub created it: an
    :class:`AccountDeletion` record or a leftover ``data/users/<name>``
    directory for that name. Other Gitea accounts with no hub user -- admins,
    service and agent accounts -- are only counted, never purged.
    """
    from apps.infra.project_app.services.filesystem.permissions import (
        get_user_data_root,
    )

    live_names = set(User.objects.values_list("username", flat=True))
    live_lower = {n.lower() for n in live_names}
    live_ids = {str(i) for i in User.objects.values_list("pk", flat=True)}
    result: dict = {
        "user_dirs": {},
        "id_dirs": {},
        "gitea": [],
        "gitea_unattributed": 0,
        "store_tenants": [],
        "errors": {},
    }

    users_roots = [get_user_data_root(User(username="x")).parent]
    root = getattr(settings, "USER_DATA_ROOT", None)
    if root:
        extra = Path(root) if Path(root).name == "users" else Path(root) / "users"
        if extra not in users_roots:
            users_roots.append(extra)
    for users_root in users_roots:
        if not users_root.is_dir():
            continue
        for child in users_root.iterdir():
            if child.name.startswith("."):
                continue  # the Hub's own (project_work.FOLDER), no user's
            if child.is_dir() and child.name not in live_names:
                result["user_dirs"].setdefault(child.name, []).append(child)
    for base in (
        Path(settings.MEDIA_ROOT) / "users",
        Path(settings.MEDIA_ROOT) / "user_containers",
    ):
        if not base.is_dir():
            continue
        for child in base.iterdir():
            if child.is_dir() and child.name.isdigit() and child.name not in live_ids:
                result["id_dirs"].setdefault(child.name, []).append(child)

    if gitea_client_factory is not None:
        try:
            gitea_users = gitea_client_factory().list_users_admin()
        except Exception as exc:  # noqa: BLE001 - reported, not fatal
            result["errors"]["gitea"] = f"{type(exc).__name__}: {exc}"
        else:
            evidence = {n.lower() for n in result["user_dirs"]} | {
                n.lower()
                for n in AccountDeletion.objects.values_list("username", flat=True)
            }
            for g in gitea_users:
                login = g.get("login") or ""
                if g.get("is_admin") or login.lower() in live_lower:
                    continue
                if login.lower() in evidence:
                    result["gitea"].append(login)
                else:
                    result["gitea_unattributed"] += 1

    from apps.infra.project_app.services.project_store_provisioning import (
        list_tenant_principals,
        provisioning_configured,
    )

    if provisioning_configured():
        from apps.infra.project_app.models import ProjectStoreTenant

        known = {
            f"scitex_t_{t.hex}"
            for t in ProjectStoreTenant.objects.values_list("tenant_id", flat=True)
        }
        try:
            principals = list_tenant_principals()
        except Exception as exc:  # noqa: BLE001
            result["errors"]["clew_store"] = f"{type(exc).__name__}: {exc}"
        else:
            result["store_tenants"] = sorted(
                p.removeprefix("scitex_t_") for p in principals - known
            )
    return result


def orphan_counts(orphans: dict) -> dict:
    """Counts and bytes only -- safe to print (no names)."""
    user_dir_paths = [p for ps in orphans["user_dirs"].values() for p in ps]
    id_dir_paths = [p for ps in orphans["id_dirs"].values() for p in ps]
    return {
        "orphan_user_dirs": len(user_dir_paths),
        "orphan_user_dirs_bytes": sum(_dir_size(p) for p in user_dir_paths),
        "orphan_id_dirs": len(id_dir_paths),
        "orphan_id_dirs_bytes": sum(_dir_size(p) for p in id_dir_paths),
        "orphan_gitea_users": len(orphans["gitea"]),
        "gitea_users_without_hub_user_unattributed": orphans["gitea_unattributed"],
        "orphan_store_tenants": len(orphans["store_tenants"]),
        "errors": sorted(orphans["errors"]),
    }


def purge_orphan(
    *,
    username: str = "",
    user_id: int = 0,
    paths: list[Path] = (),
    gitea_login: str = "",
    tenant_id: str = "",
    requested_by: Optional[User] = None,
    gitea_client_factory: Callable = _default_gitea_client,
) -> AccountDeletion:
    """Remove artifacts of one already-deleted user; audited like a deletion."""
    if username and User.objects.filter(username=username).exists():
        raise AccountDeletionRefused(f"{username!r} is a live account")
    if gitea_login and User.objects.filter(username__iexact=gitea_login).exists():
        raise AccountDeletionRefused(f"Gitea user {gitea_login!r} has a live account")
    if user_id and User.objects.filter(pk=user_id).exists():
        raise AccountDeletionRefused(f"user #{user_id} is a live account")
    record = AccountDeletion.objects.create(
        user_id=user_id or 0,
        username=username or gitea_login,
        source=AccountDeletion.Source.OPERATOR,
        requested_by_id=getattr(requested_by, "pk", None),
        requested_by_username=getattr(requested_by, "username", "") or "",
        snapshot={
            "orphan": True,
            "store_tenant_ids": [tenant_id] if tenant_id else [],
        },
        attempts=1,
    )

    if paths:
        _run(record, "files", lambda: _remove_paths(list(paths)))
    if gitea_login:
        # An operator names one account of the Git server: its id is looked up here.
        from apps.infra.gitea_app.services.own_account import found

        _run(
            record,
            "gitea",
            lambda: _purge_gitea(
                gitea_login,
                gitea_client_factory,
                (found(gitea_client_factory(), gitea_login) or {}).get("id"),
            ),
        )
    if tenant_id:
        _run(record, "clew_store", lambda: _deprovision_store([tenant_id]))
    if record.failed_steps():
        record.status = AccountDeletion.Status.FAILED
        record.save(update_fields=["status", "updated_at"])
        raise AccountDeletionIncomplete(record)
    record.status = AccountDeletion.Status.COMPLETED
    record.completed_at = timezone.now()
    record.save(update_fields=["status", "completed_at", "updated_at"])
    return record
