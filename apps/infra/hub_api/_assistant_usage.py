"""``hub/assistant-months``: the assistant pane's own cost on a project, per month.

* ``GET /api/v1/hub/assistant-months/{month}?project=owner/slug`` (``month`` is
  ``YYYY-MM`` or ``current``): the caller's pane turns on that project, its
  model rounds with the provider's input/output tokens and time, and its app
  action runs and time, also per action. ``cached_tokens`` is what providers
  read from their prompt cache, out of ``cache_known_for_tokens`` input tokens
  (the rounds whose provider says so).

Read from the pane's step log (``llm_app.AssistantStep``) by
``llm_app.assistant.usage.assistant_usage``; an app's own monthly measurement
(SERI's ``metrics.summary``) can show these next to its pipeline steps. Not
booked by the meter: reading a bill costs nothing.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation

from ._common import user_of
from ._files import project_of

OPERATIONS = (
    ApiOperation(
        "hub",
        "assistant-months",
        "get",
        f"{__name__}:get_assistant_month",
        summary=(
            "The assistant pane's model tokens and time and app-action time on "
            "a project for one month (YYYY-MM or current)"
        ),
        project_scoped=True,
    ),
)


def get_assistant_month(call) -> dict:
    from apps.infra.llm_app.assistant.usage import assistant_usage

    project = project_of(call)
    month = None if call.id == "current" else call.id
    try:
        return assistant_usage(
            user_of(call),
            f"{project.owner.username}/{project.slug}",
            month,
            since=project.created_at,
        )
    except ValueError as exc:
        raise ApiProblem(400, "api.invalid_params", str(exc)) from exc


# EOF
