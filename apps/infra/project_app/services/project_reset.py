"""Return a project to its initial state: 「初期状態に戻す」.

Operator, 2026-12-17: while developing, one action should put a project back
to how it started, so each check begins clean. Git history is kept and the
AI pane starts a new conversation. A development aid: offered only when
``settings.SCITEX_HUB_PROJECT_RESET_ENABLED`` is on (default off), and only
to the project's owner or staff who can edit it.

What a reset does, in order:

1. **Files tracked by Git** go back to the tree of the project's first
   commit. Files added since are removed, changed ones restored, deleted ones
   brought back; uncommitted edits are discarded. History is not rewritten:
   the result is recorded as ONE new commit, ``Reset to initial state``, so
   every earlier state can still be checked out.
2. **Untracked files are removed**, ignored ones included: this is where apps
   keep their working data and outputs (``.scitex/<app>/``: Writer builds,
   Live Paper bundles, Clew run records, SERI drafts ...). Data the user
   added and committed in the first commit is tracked, so it is kept.
   Two untracked paths are identities, not outputs, and are kept
   (:data:`PRESERVED_PATHS`). Nested Git repositories are never removed.
3. **The AI pane starts over** for this project: the conversations that talked
   about it are archived (still listed under archived chats, never deleted),
   pending confirmations are refused, and the pane's step record no longer
   ties earlier steps to the project, so its suggestions start from the
   beginning.

:func:`reset_plan` lists all of this without changing anything (the confirm
dialog shows it); :func:`reset_project` does it.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

logger = logging.getLogger(__name__)

RESET_COMMIT_MESSAGE = "Reset to initial state"

#: Untracked paths a reset keeps: they identify the project to other stores
#: rather than hold its outputs. Clew's scope id is also recorded in the Hub's
#: database (``ProjectStoreScope``); the Scholar link points at the owner's
#: library, outside the project.
PRESERVED_PATHS = (".scitex/clew/project-id", ".scitex/scholar/library")

#: The most paths of each kind a plan lists (counts are always complete).
MAX_LISTED = 50


class ResetUnavailable(Exception):
    """The project cannot be reset (no local Git repository, no commit)."""


@dataclass
class ResetPlan:
    """What a reset would change, from the project's current state."""

    initial_commit: str
    added: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)
    untracked: list[str] = field(default_factory=list)
    conversations: int = 0

    def as_dict(self) -> dict:
        return {
            "initial_commit": self.initial_commit,
            "removed_files": self.added[:MAX_LISTED],
            "removed_files_count": len(self.added),
            "restored_files": self.restored[:MAX_LISTED],
            "restored_files_count": len(self.restored),
            "removed_untracked": self.untracked[:MAX_LISTED],
            "removed_untracked_count": len(self.untracked),
            "archived_conversations_count": self.conversations,
            "confirm_text": describe(self),
        }


# --------------------------------------------------------------------------
# who may reset
# --------------------------------------------------------------------------


def reset_enabled() -> bool:
    return bool(getattr(settings, "SCITEX_HUB_PROJECT_RESET_ENABLED", False))


def may_reset(user, project) -> bool:
    """Owner, or staff who can edit it; never anyone while the switch is off."""
    return reset_enabled() and owner_or_editing_staff(user, project)


def owner_or_editing_staff(user, project) -> bool:
    """The owner, or staff who can edit it, of a project with files on this Hub."""
    if project is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(project, "project_type", "local") != "local":
        return False
    is_owner = project.owner_id == user.pk
    return (is_owner or user.is_staff) and project.can_edit(user)


# --------------------------------------------------------------------------
# git
# --------------------------------------------------------------------------


def run_git(root: Path, *args: str, env: dict | None = None) -> str:
    from apps.infra.project_app.views.repository.api.git_utils import (
        run_git_command,
    )

    ok, out, err = run_git_command(
        root, ["-c", "core.quotepath=off", *args], timeout=120, extra_env=env
    )
    if not ok:
        raise ResetUnavailable(f"git {args[0]} failed: {err.strip()[:300]}")
    return out


def project_root(project) -> Path:
    from apps.infra.project_app.views.repository.api.git_utils import (
        get_project_path,
    )

    root = get_project_path(project)
    if root is None or not Path(root).is_dir():
        raise ResetUnavailable("the project has no local directory")
    root = Path(root)
    if not (root / ".git").exists():
        raise ResetUnavailable("the project directory is not a Git repository")
    return root


def initial_commit(root: Path) -> str:
    """The first commit of the current branch (the oldest root commit)."""
    roots = run_git(root, "rev-list", "--max-parents=0", "--reverse", "HEAD").split()
    if not roots:
        raise ResetUnavailable("the project has no commit yet")
    return roots[0]


def _exclude_args() -> list[str]:
    return [arg for path in PRESERVED_PATHS for arg in ("-e", path)]


def _untracked(root: Path) -> list[str]:
    out = run_git(root, "clean", "-n", "-d", "-x", *_exclude_args())
    prefix = "Would remove "
    return [line[len(prefix) :] for line in out.splitlines() if line.startswith(prefix)]


def _tracked_changes(root: Path, commit: str) -> tuple[list[str], list[str]]:
    """``(added, restored)``: tracked files a reset removes, and restores.

    The work tree (staged and unstaged edits included) against the first
    commit: ``A`` is a file the first commit did not have.
    """
    added, restored = [], []
    out = run_git(root, "diff", "--name-status", "--no-renames", "-z", commit)
    parts = out.split("\0")
    # "-z" ends the list with a NUL, so the last (empty) part has no pair.
    for status, path in zip(parts[0::2], parts[1::2], strict=False):
        if path:
            (added if status == "A" else restored).append(path)
    return sorted(added), sorted(restored)


# --------------------------------------------------------------------------
# the AI pane
# --------------------------------------------------------------------------


def _project_names(project) -> set[str]:
    return {project.slug, f"{project.owner.username}/{project.slug}"}


def _scoped_to(history_scope: str, names: set[str]) -> bool:
    """Whether a message's ``[destination, project, clearance]`` scope names the
    project (older messages have no clearance)."""
    try:
        scope = json.loads(history_scope)
    except (TypeError, ValueError):
        return False
    return isinstance(scope, list) and len(scope) in (2, 3) and scope[1] in names


def _conversations(project, users):
    from apps.infra.llm_app.models import ChatMessage, ChatSession

    names = _project_names(project)
    candidates = ChatMessage.objects.filter(
        session__user__in=users,
        session__is_archived=False,
        history_scope__contains=project.slug,
    ).values_list("session_id", "history_scope")
    ids = {sid for sid, scope in candidates if _scoped_to(scope, names)}
    return ChatSession.objects.filter(pk__in=ids)


def conversation_count(project, user) -> int:
    """How many conversations :func:`start_new_conversation` would archive."""
    return _conversations(project, _pane_users(project, user)).count()


def _pane_users(project, user) -> list:
    return [project.owner] if project.owner_id == user.pk else [project.owner, user]


def start_new_conversation(project, user) -> int:
    """Archive the project's conversations and detach its pane steps."""
    from apps.infra.llm_app.models import AssistantStep

    archived = _conversations(project, _pane_users(project, user)).update(
        is_archived=True
    )
    refs = _project_names(project)
    steps = AssistantStep.objects.filter(project_ref__in=refs)
    steps.filter(status="needs_confirmation").update(status="refused")
    steps.update(project_ref="")
    return archived


# --------------------------------------------------------------------------
# plan and reset
# --------------------------------------------------------------------------


def reset_plan(project, user) -> ResetPlan:
    root = project_root(project)
    commit = initial_commit(root)
    added, restored = _tracked_changes(root, commit)
    return ResetPlan(
        initial_commit=commit,
        added=added,
        restored=restored,
        untracked=_untracked(root),
        conversations=conversation_count(project, user),
    )


def reset_project(project, user) -> dict:
    """Reset ``project`` (the caller checked :func:`may_reset`); the plan done."""
    from apps.infra.project_app.views.repository.api.git_utils import (
        git_identity_env,
    )

    plan = reset_plan(project, user)
    root = project_root(project)
    commit = plan.initial_commit
    # Index and work tree become the first commit's tree; files tracked now
    # but absent there leave the work tree. HEAD does not move.
    run_git(root, "read-tree", "--reset", "-u", commit)
    run_git(root, "clean", "-f", "-d", "-x", *_exclude_args())
    run_git(
        root,
        "commit",
        "--allow-empty",
        "--no-verify",
        "-m",
        RESET_COMMIT_MESSAGE,
        "-m",
        f"Restores the tree of the initial commit {commit[:12]}.",
        env=git_identity_env(user),
    )
    head = run_git(root, "rev-parse", "HEAD").strip()
    archived = start_new_conversation(project, user)
    logger.info("project %s reset to %s as %s", project.pk, commit[:12], head[:12])
    return {**plan.as_dict(), "commit": head, "archived_conversations": archived}


def describe(plan: ResetPlan) -> str:
    """The confirm dialog's text, in the request's language."""
    lines = [
        _("Reset this project to its initial state?"),
        "",
        _("This will:"),
    ]
    lines.append(
        "- "
        + ngettext(
            "remove %(count)d file added since the first commit",
            "remove %(count)d files added since the first commit",
            len(plan.added),
        )
        % {"count": len(plan.added)}
    )
    lines.append(
        "- "
        + ngettext(
            "restore %(count)d changed or deleted file",
            "restore %(count)d changed or deleted files",
            len(plan.restored),
        )
        % {"count": len(plan.restored)}
    )
    lines.append(
        "- "
        + ngettext(
            "delete %(count)d untracked item (app outputs such as .scitex/)",
            "delete %(count)d untracked items (app outputs such as .scitex/)",
            len(plan.untracked),
        )
        % {"count": len(plan.untracked)}
    )
    lines.append(
        "- "
        + ngettext(
            "archive %(count)d AI conversation about this project and start a new one",
            "archive %(count)d AI conversations about this project and start a new one",
            plan.conversations,
        )
        % {"count": plan.conversations}
    )
    shown = (plan.added + plan.untracked)[:10]
    if shown:
        lines += ["", _("Removed:")] + [f"  {path}" for path in shown]
        rest = len(plan.added) + len(plan.untracked) - len(shown)
        if rest > 0:
            lines.append("  " + _("… and %(count)d more") % {"count": rest})
    lines += [
        "",
        _(
            "Git history is kept: the reset is saved as a new commit "
            "“Reset to initial state”, so files that were committed can be "
            "recovered. Untracked files are deleted for good."
        ),
    ]
    return "\n".join(lines)
