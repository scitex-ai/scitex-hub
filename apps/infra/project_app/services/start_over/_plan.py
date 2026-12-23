"""What "Start over" would take and what stays, for the user to decide."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from config.data_roots import orgs_data_root, users_data_root

from .. import project_reset, project_work
from ..safe_move import open_folder
from . import _made
from ._kept import KEPT_DAYS
from ._made import Thing, and_above

#: The most paths of one kind the answers list (counts are always complete).
MAX_LISTED = 50


def may_start_over(user, project) -> bool:
    """Owner, or staff who can edit it; never anyone while the switch is off.

    Not for the home project: its folder is a link to the owner's whole home.
    """
    return (
        project_work.enabled()
        and project_reset.owner_or_editing_staff(user, project)
        and not project.is_home
    )


@contextmanager
def project_folder(project) -> Iterator[tuple[Path, int]]:
    """The project's folder, open, reached from the Hub's data without links."""
    from ..filesystem.paths import get_project_base_path

    root = Path(get_project_base_path(project)) / project.slug
    data = next(
        (d for d in (users_data_root(), orgs_data_root()) if root.is_relative_to(d)),
        None,
    )
    if data is None:
        raise project_reset.ResetUnavailable("the project is not in the Hub's data")
    opened = open_folder(data.resolve(), root.relative_to(data).parts)
    try:
        folder = opened.__enter__()
    except OSError as problem:
        raise project_reset.ResetUnavailable(
            f"the project has no folder of its own on this Hub: {problem.strerror}"
        ) from problem
    try:
        yield root, folder
    finally:
        opened.__exit__(None, None, None)


@dataclass
class Plan:
    """What would go and what stays, from the project's current state."""

    goes: list[Thing] = field(default_factory=list)
    published: list[Thing] = field(default_factory=list)
    stays: list[Thing] = field(default_factory=list)
    others: list[str] = field(default_factory=list)
    conversations: int = 0
    busy: bool = False

    @property
    def stays_to_name(self) -> list[Thing]:
        """What stays, without the insides of published things: those are named."""
        published = {thing.path for thing in self.published}
        return [t for t in self.stays if published.isdisjoint(and_above(t.path))]

    def as_dict(self) -> dict:
        stays = self.stays_to_name
        return {
            "goes": _groups(self.goes),
            "published": _groups(self.published),
            "stays": [
                {"path": t.path, "label": t.label and _(t.label), "reason": t.reason}
                for t in stays[:MAX_LISTED]
            ],
            "stays_count": len(stays),
            "others": self.others[:MAX_LISTED],
            "others_count": len(self.others),
            "archived_conversations_count": self.conversations,
            "busy": busy_text() if self.busy else "",
            "kept_days": KEPT_DAYS,
            "confirm_text": describe(self),
        }


def _groups(things: list[Thing]) -> list[dict]:
    """The things under their labels: one line of the dialog each."""
    groups: dict[str, dict] = {}
    for thing in things:
        group = groups.setdefault(
            thing.label, {"label": _(thing.label), "edited": False, "paths": []}
        )
        group["edited"] = group["edited"] or thing.edited
        group["paths"].append(thing.path)
    return list(groups.values())


def look_through(root: Path, folder: int, declared: tuple) -> Plan:
    """The plan for the project at *root*, open as *folder*, by what is *declared*."""
    plan = Plan()
    whole: dict[str, Thing] = {}  # what stays, or goes only when picked, as a whole
    found = _made.find(root, folder, declared)
    things = {thing.path for thing in found}
    for thing in found:  # a folder comes first
        around = next((whole[p] for p in and_above(thing.path) if p in whole), None)
        if around and (around.reason or not (thing.published or thing.reason)):
            continue  # a part of it: it stays with it, or goes with it
        if thing.reason or thing.published:
            whole[thing.path] = thing
        if thing.reason:
            plan.stays.append(thing)
            continue
        inside = _made.must_stay(folder, thing.path, things)
        plan.stays += [Thing(p, "", reason=why) for p, why in sorted(inside.items())]
        if _made.leaves_something(folder, thing.path, inside):
            (plan.published if thing.published else plan.goes).append(thing)
    going = {t.path for t in (*plan.goes, *plan.published)}
    plan.others = sorted(
        name
        for name in os.listdir(folder)
        if name not in going and not name.startswith(".")
    )
    return plan


def plan_of(project, user) -> Plan:
    """What starting over would do. Changes nothing."""
    with project_folder(project) as (root, folder):
        plan = look_through(root, folder, _made.app_made())
    plan.conversations = project_reset.conversation_count(project, user)
    try:
        with project_work.alone(project.pk):
            pass
    except project_work.ProjectBusy:
        plan.busy = True
    return plan


# --------------------------------------------------------------------------
# in words
# --------------------------------------------------------------------------


def busy_text() -> str:
    return _(
        "Work is still running in this project, so nothing was changed. "
        "Try again when it has finished."
    )


def describe(plan: Plan) -> str:
    """The plan as the AI pane's confirm card shows it, in the user's language."""
    if plan.busy:
        return busy_text()
    lines = [_("Start over and keep your sources?"), "", _("This goes:")]
    for group in _groups(plan.goes):
        lines.append(f"- {_with_count(group)}")
        if group["edited"]:
            hint = _("Corrections made by hand go too. You can bring them back.")
            lines.append(f"  {hint}")
    if not plan.goes:
        lines.append("- " + _("Nothing. Only what apps that support this have made can be taken away."))
    lines += ["", _("This stays:")]
    lines += [
        "- " + _("%(things)s (published)") % {"things": _with_count(group)}
        for group in _groups(plan.published)
    ]
    lines += [f"- {thing.path}: {thing.reason}" for thing in plan.stays_to_name[:10]]
    lines.append("- " + _("Everything else in the project, such as your sources"))
    lines += [
        "",
        ngettext(
            "You can bring it back for %(days)d day. Then it is deleted for good.",
            "You can bring it back for %(days)d days. Then it is deleted for good.",
            KEPT_DAYS,
        )
        % {"days": KEPT_DAYS},
    ]
    return "\n".join(lines)


def _with_count(group: dict) -> str:
    count = len(group["paths"])
    return f"{group['label']} ({count})" if count > 1 else group["label"]


# EOF
