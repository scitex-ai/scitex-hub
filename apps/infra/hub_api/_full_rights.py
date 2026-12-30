"""What only a person on the site, or a key with full rights, may do over the API.

A key for a program works in the user's projects. Who can see something is the
person's decision, so these are refused (403 ``hub.full_rights_needed``) unless
the caller is a signed-in person or the key holds every permission (``*``):

* making a project public or private, and creating one as public;
* a file's grade: setting it, changing the grades file, and moving, copying or
  overwriting a file so that its grade drops (the check of the assistant pane,
  ``llm_app.assistant.grade_gate``).

A permission that names such a thing itself (``hub:submissions:write``,
``hub:reviews:write``) is still enough for it: whoever ticks it means it.
"""

from __future__ import annotations

from types import SimpleNamespace

from django.utils.translation import gettext as _
from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_plugin import ApiError

CODE = "hub.full_rights_needed"
ERROR = ApiError(CODE, 403, "Only on the site, or with a key with full rights")


def visibility_words() -> str:
    return _(
        "This key may not change who can see the project. Do it on the site, or use "
        "a key with full rights."
    )


def grade_words() -> str:
    return _(
        "This key may not change which AI may receive a file. Do it on the site, or "
        "use a key with full rights."
    )


def has_full_rights(call) -> bool:
    """A signed-in person, or a key that holds every permission."""
    return call.caller.via == "session" or "*" in (call.caller.scopes or ())


def visibility_gate(call, now: str) -> None:
    """Refuse a call that would change *now*, who can see the project."""
    if call.params.get("visibility", now) != now and not has_full_rights(call):
        raise ApiProblem(403, CODE, visibility_words())


def grades_gate(call, project, *paths) -> None:
    """Refuse a call that would change a grade; *paths* are what it touches.

    Each path is relative to the project and resolved.
    """
    if has_full_rights(call):
        return
    from apps.infra.llm_app.assistant import grade_gate

    op = SimpleNamespace(verb=call.operation.verb, package=call.operation.package)
    if (
        op.verb == "grade"
        or any(grade_gate.touches_grades_file(path) for path in paths)
        or grade_gate.regrade_refusal(
            SimpleNamespace(project=project), op, {**call.params, "file_id": call.id}
        )
        is not None
    ):
        raise ApiProblem(403, CODE, grade_words())


# EOF
