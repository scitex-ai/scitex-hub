"""Whose SciTeX Workspace runs a project: its OWNER's, for every caller.

Operator rulings 2026-12-22: uid 3403 ("no stopgaps, no odd fallbacks"),
uid 3401 (an organisation gets an account with the same mechanism as a user),
uid 3411 1a (the organisation's plan pays its compute), uid 3423 (payment and
management belong to the payer). Design:
``GITIGNORED/design-workspace-per-owner-no-fallback.md``.

* **A person's project:** the person's Workspace, which mounts
  ``data/users/<user>`` at ``/home/<user>``. A collaborator's call runs
  there too, for the collaborator, billed to the owner.
* **An organisation's project:** the organisation's Workspace, run by its
  service account (``organizations_app.service_account``, created on first
  need), which mounts ``data/organizations/<org>`` at ``/home/<org>``; the
  organisation's plan pays. A member's call runs there, for the member.

Either way the project is at ``/home/<owner>/proj/<slug>``
(:func:`container_project_dir`). Before anything runs, the caller passes the
Hub's project permission check (:func:`require_access`), and the project's
folder must be inside the owner's home as the Workspace mounts it
(:func:`require_in_home`): a remote (SSHFS) project's mount is on this host
only, so it cannot run tools yet. A start the owner's plan refuses fails with
the payer named (:func:`payer_refused`); the caller is never charged.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Optional

from django.utils.translation import gettext as _


@dataclasses.dataclass(frozen=True)
class Owner:
    """The owner of a project: its Workspace's account and its payer."""

    #: The Workspace's ``User``: the person, or the organisation's service
    #: account. Its username names the Workspace (instance, jobs, ``/home``).
    account: Any
    #: The ``Organization`` for an organisation's project, else ``None``.
    organization: Any = None

    @classmethod
    def of_user(cls, user) -> "Owner":
        return cls(account=user)

    @property
    def username(self) -> str:
        return self.account.username

    @property
    def name(self) -> str:
        """How the owner is named in a message: the organisation or the person."""
        if self.organization is not None:
            return self.organization.slug or self.organization.name
        return self.account.username

    def serves(self, caller) -> bool:
        """Whether *caller* runs in their own Workspace (a person's own project)."""
        return (
            self.organization is None and getattr(caller, "pk", None) == self.account.pk
        )


def owner_name(project) -> str:
    """The username of the Workspace that runs *project* (no account is created).

    An organisation's project: the organisation's slug, its service account's
    username. Any other: the project owner's username.
    """
    if project.org_owner_id is not None:
        return project.org_owner.slug or ""
    return project.owner.username


def container_project_dir(project) -> str:
    """Where the owner's Workspace sees *project*: ``/home/<owner>/proj/<slug>``."""
    return f"/home/{owner_name(project)}/proj/{project.slug}"


def owner_home(project) -> Path:
    """The folder on this host that the owner's Workspace mounts at ``/home/<owner>``."""
    from apps.infra.project_app.services.filesystem.paths import (
        get_org_base_path,
        get_user_base_path,
    )

    if project.org_owner_id is not None:
        return get_org_base_path(project.org_owner).parent
    return get_user_base_path(project.owner).parent


def owner_of(project) -> Owner:
    """The owner of *project*, the organisation's service account created on need.

    Raises ``user_workspace.WorkspaceUnavailable`` when the organisation cannot
    have its account (``ServiceAccountUnavailable``).
    """
    from apps.infra.organizations_app.service_account import (
        ServiceAccountUnavailable,
        service_account_for,
    )

    from .user_workspace import WorkspaceUnavailable

    if project.org_owner_id is None:
        return Owner(account=project.owner)
    org = project.org_owner
    try:
        account = service_account_for(org)
    except ServiceAccountUnavailable as exc:
        raise WorkspaceUnavailable(
            str(exc), _("SciTeX support has to rename the organisation or the account.")
        ) from exc
    return Owner(account=account, organization=org)


def require_access(caller, project) -> None:
    """The Hub's project permission check, before anything runs or starts.

    ``filesystem.permissions.is_project_member``: the owner, or a
    collaborator whose access has not expired. Anyone else (another member
    of the organisation who is not on the project, a visitor of a public
    project) is refused.
    """
    from apps.infra.project_app.services.filesystem.permissions import (
        is_project_member,
    )

    from .user_workspace import WorkspaceUnavailable

    if not is_project_member(caller, project):
        raise WorkspaceUnavailable(
            _("You are not a member of %(project)s, so its tools can't run for you.")
            % {"project": project.slug},
            _("Ask the project's owner to add you as a collaborator."),
        )


def require_in_home(project, project_dir: Path) -> None:
    """*project_dir* must be ``<owner's home>/proj/<slug>``, as the Workspace mounts it."""
    from .user_workspace import WorkspaceUnavailable

    expected = owner_home(project) / "proj" / project.slug
    if Path(project_dir).resolve() == expected.resolve():
        return
    if project.project_type != "local":
        raise remote_unavailable()
    raise WorkspaceUnavailable(
        _(
            "This project's folder is not in %(owner)s's home, which the SciTeX "
            "Workspace mounts."
        )
        % {"owner": owner_name(project)},
        _("SciTeX support has to move the project into its owner's home."),
    )


def remote_unavailable():
    """The failure of a remote (SSHFS) project: no Workspace has its mount."""
    from .user_workspace import WorkspaceUnavailable

    return WorkspaceUnavailable(
        _(
            "Remote projects can't run tools yet: their folder is mounted on "
            "the Hub only, not in a SciTeX Workspace."
        ),
        _("Run the tool on the remote machine, from the project's terminal."),
    )


# --- messages that name the owner -------------------------------------------


def starting_label(owner: Optional[Owner] = None, caller=None) -> str:
    """The step line shown while the owner's Workspace starts."""
    if owner is None or owner.serves(caller):
        return _("Starting SciTeX Workspace…")
    return _("Starting %(owner)s's SciTeX Workspace…") % {"owner": owner.name}


def restarting_label(owner: Owner, caller, needed: str, ran: str) -> str:
    """The step line shown while an unused Workspace changes its image."""
    if owner.serves(caller):
        text = _("Restarting SciTeX Workspace on %(needed)s (it ran %(ran)s)…")
    else:
        text = _(
            "Restarting %(owner)s's SciTeX Workspace on %(needed)s (it ran %(ran)s)…"
        )
    return text % {"owner": owner.name, "needed": needed, "ran": ran}


def ran_note(owner: Owner, caller, job_id: str) -> str:
    """Where a run ran, and for whom."""
    if owner.serves(caller):
        return _("ran in your SciTeX Workspace (job %(job)s)") % {"job": job_id}
    return _("ran in %(owner)s's SciTeX Workspace for %(member)s (job %(job)s)") % {
        "owner": owner.name,
        "member": caller.username,
        "job": job_id,
    }


def _admins(org) -> str:
    names = org.admin_usernames()
    return ", ".join(names) if names else _("none yet")


def payer_refusal_why(code: str) -> str:
    """Why a payer's plan refuses new compute (a ``gate.Refused`` code), as
    the end of a sentence about the payer ("its ...")."""
    if code == "spend_cap_reached":
        return _("its computing time for this month is used up.")
    if code == "account_restricted":
        return _("its account is restricted because a payment did not go through.")
    return _("it may not start new compute right now (%(code)s).") % {"code": code}


def payer_refused(owner: Owner, caller, refused):
    """The failure of a start the owner's plan refused (``gate.Refused``).

    Own project: the gate's own message and link. Otherwise the payer is
    named with who can fix it: the organisation's administrators, or the
    project's owner. The caller is never charged instead.
    """
    from .user_workspace import WorkspaceUnavailable, workspace_url

    if owner.serves(caller):
        return WorkspaceUnavailable(refused.message, url=workspace_url())
    reason = _("%(owner)s's plan cannot pay for this run: %(why)s") % {
        "owner": owner.name,
        "why": payer_refusal_why(refused.code),
    }
    org = owner.organization
    if org is None:
        return WorkspaceUnavailable(reason, _who_helps(owner, refused))
    # Its Billing page: an administrator sees there what the plan has; anyone
    # else is told there who the administrators are.
    return WorkspaceUnavailable(
        reason, _who_helps(owner, refused), org.get_billing_url()
    )


def _who_helps(owner: Owner, refused) -> str:
    """What lifts the refusal, and who can do it. It fits the payer's plan: a
    cap is raised only where there is one."""
    from apps.infra.spend_app.services.refusal_words import starts_again

    org = owner.organization
    names = {
        "owner": owner.name,
        "admins": _admins(org) if org is not None else "",
        "on": f"{starts_again():%Y-%m-%d}",
    }
    if refused.code == "account_restricted" and org is not None:
        text = _(
            "An administrator of %(owner)s (%(admins)s) can settle the payment; the "
            "run is never charged to you."
        )
    elif refused.code == "account_restricted":
        text = _(
            "%(owner)s, the project's owner, can settle the payment; the run is "
            "never charged to you."
        )
    elif not refused.can_raise_cap:
        text = _(
            "Runs start again on %(on)s (UTC). You can go on editing the files; the "
            "run is never charged to you."
        )
    elif org is not None:
        text = _(
            "An administrator of %(owner)s (%(admins)s) can raise its monthly cap, or "
            "runs start again on %(on)s (UTC); the run is never charged to you."
        )
    else:
        text = _(
            "%(owner)s, the project's owner, can raise the monthly cap, or runs start "
            "again on %(on)s (UTC); the run is never charged to you."
        )
    return text % names


# EOF
