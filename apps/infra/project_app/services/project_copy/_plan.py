"""Planning a copy, in the request: who may copy, to where, and whether it fits."""

from __future__ import annotations

import logging
from pathlib import Path

from django.contrib.auth import get_user_model

from apps.infra.platform_app.services.paths import resolve_within

from ...models import Project, ProjectCopy
from ..project_creation import user_project_path
from ._common import (
    _SKIPPED_CAP,
    GIB,
    CopyRefused,
    _source_root,
    _tree_bytes,
    scan,
)

logger = logging.getLogger(__name__)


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


def _single_component(base: Path, text: str) -> str:
    """``text`` if it names exactly one entry directly under ``base``, else "".

    Goes through ``platform_app.services.paths.resolve_within``, the hub's one
    containment check (and the barrier the CodeQL model pack knows), so the
    value returned is the validated path's own name, not the form text.
    """
    text = (text or "").strip()
    if not text or text in (".", ".."):
        return ""
    resolved = resolve_within(base, text)
    if resolved is None or resolved.name != text:
        return ""
    if resolved.parent != resolve_within(base, ""):
        return ""
    return resolved.name


def plan_copy(actor, source: Project, target_username: str, name: str) -> ProjectCopy:
    """Check everything, then record a pending copy. Raises :class:`CopyRefused`.

    Owner only: ``actor`` must own ``source``. A collaborator, the target, or
    anyone else is refused with the same message, so the answer does not
    reveal more than the project page already does.
    """
    from scitex_hub.project import validate_project_name

    if not getattr(actor, "is_authenticated", False) or source.owner_id != actor.pk:
        raise CopyRefused("Only the owner of a project can copy it.")
    root = _source_root(source)

    User = get_user_model()
    # The account name becomes a folder (data/users/<name>/): accept it only as
    # one path component under the users folder, never as raw form text.
    users_dir = user_project_path(actor, "x").parent.parent.parent
    account = _single_component(users_dir, (target_username or "").lstrip("@"))
    target_owner = (
        User.objects.filter(username=account, is_active=True).first()
        if account
        else None
    )
    if target_owner is None:
        raise CopyRefused("There is no active account with that name.")

    name = (name or "").strip()
    valid, error = validate_project_name(name)
    if not valid:
        raise CopyRefused(error or "That name is not a valid project name.")
    # From here on the name is the last component of a path proven to sit
    # directly under the target's project folder, never the raw form value.
    name = _single_component(user_project_path(target_owner, "x").parent, name)
    if not name:
        raise CopyRefused("That name is not a valid project name.")
    if Project.objects.filter(owner=target_owner, slug=name).exists() or (
        Project.objects.filter(owner=target_owner, name=name).exists()
    ):
        raise CopyRefused("That account already has a project with this name.")
    if PendingCopies.target_taken(target_owner, name):
        raise CopyRefused("A copy with this name is already in progress.")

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
