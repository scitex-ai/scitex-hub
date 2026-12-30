"""Planning a copy, in the request: who may copy, to where, and whether it fits."""

from __future__ import annotations

import logging

from django.contrib.auth import get_user_model

from ...models import Project, ProjectCopy
from ._common import (
    _SKIPPED_CAP,
    GIB,
    CopyRefused,
    _source_root,
    _tree_bytes,
    check_findings,
    scan,
)

logger = logging.getLogger(__name__)

#: How many "-copy-N" names to try before giving up.
_MAX_COPY_SUFFIX = 99


def _check_quotas(target_owner, incoming: int) -> None:
    from apps.infra.spend_app.services import gate, usage

    try:
        gate.require_new_project(target_owner)
        if not gate.has_account(target_owner):
            return
        total_gb = int(gate.effective_quotas(target_owner)["storage"]["total_gb"])
        used = usage.current_snapshot(target_owner).storage_bytes
    except gate.Refused as exc:
        raise CopyRefused(
            f"The target account cannot take a new project: {exc}"
        ) from exc
    if used + incoming > total_gb * GIB:
        raise CopyRefused(
            f"The copy ({incoming / GIB:.2f} GB) does not fit in the target "
            f"account's {total_gb} GB storage."
        )


def _taken(target_owner, name: str) -> bool:
    return (
        Project.objects.filter(owner=target_owner, slug=name).exists()
        or Project.objects.filter(owner=target_owner, name=name).exists()
        or PendingCopies.target_taken(target_owner, name)
    )


def copy_name(source: Project, target_owner) -> str:
    """The new project's name, made from the source's own name.

    Never typed by anyone: the source name in another account, else
    ``<name>-copy``, ``<name>-copy-2``, ... -- the first that passes the
    project-name rule and is free in the target account. (The owner can
    rename the copy afterwards like any project.)
    """
    from scitex_hub.project import validate_project_name

    base = source.slug
    candidates = [] if target_owner.pk == source.owner_id else [base]
    candidates.append(f"{base}-copy")
    candidates += [f"{base}-copy-{n}" for n in range(2, _MAX_COPY_SUFFIX + 1)]
    for name in candidates:
        if validate_project_name(name)[0] and not _taken(target_owner, name):
            return name
    raise CopyRefused("That account has no free name for this copy.")


def plan_copy(actor, source: Project, target_username: str) -> ProjectCopy:
    """Check everything, then record a pending copy. Raises :class:`CopyRefused`.

    Owner only: ``actor`` must own ``source``. A collaborator, the target, or
    anyone else is refused with the same message, so the answer does not
    reveal more than the project page already does.
    """
    if not getattr(actor, "is_authenticated", False) or source.owner_id != actor.pk:
        raise CopyRefused("Only the owner of a project can copy it.")
    root = _source_root(source)

    wanted = (target_username or "").strip().lstrip("@")
    target_owner = (
        get_user_model().objects.filter(username=wanted, is_active=True).first()
        if wanted
        else None
    )
    if target_owner is None:
        raise CopyRefused("There is no active account with that name.")
    check_findings(source, target_owner)
    name = copy_name(source, target_owner)

    entries, skipped = scan(root)
    files = [e for e in entries if e.kind == "file"]
    tree_bytes = sum(e.size for e in files)
    incoming = tree_bytes + _tree_bytes(root / ".git")
    _check_quotas(target_owner, incoming)

    record = ProjectCopy.objects.create(
        actor=actor,
        source=source,
        target_owner=target_owner,
        source_label=f"{source.owner.username}/{source.slug}",
        target_label=f"{target_owner.username}/{name}",
        files_total=len(files),
        bytes_total=tree_bytes,
        skipped=skipped[:_SKIPPED_CAP],
    )
    # Names live in the row; the log carries only numbers (no user text in logs).
    logger.info(
        "Project copy #%s planned by user %s (%d files, %d bytes)",
        record.pk,
        actor.pk,
        len(files),
        incoming,
    )
    return record


class PendingCopies:
    """A copy not yet finished reserves its target name."""

    @staticmethod
    def target_taken(target_owner, name: str) -> bool:
        return ProjectCopy.objects.filter(
            target_owner=target_owner,
            target_label=f"{target_owner.username}/{name}",
            status__in=[ProjectCopy.Status.PENDING, ProjectCopy.Status.RUNNING],
        ).exists()
