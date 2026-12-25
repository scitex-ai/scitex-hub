"""App actions the assistant runs for the user, delivered to the model as tools.

Operator, 2026-12-16: "the AI on the right does it" — a user asks the pane
"compile the PDF in Writer and open it in Live Paper" and the assistant does
both; the UI tells people to ask the AI rather than listing manual steps.

An action wraps an endpoint the app already serves (its HTTP API), run with
the identity of the chat request, so permissions, quotas and metering are the
endpoint's own. Each app contributes a module listed in
``settings.SCITEX_HUB_ASSISTANT_ACTION_MODULES`` that exposes ``ACTIONS``, a
list of :class:`AssistantAction`. See docs/development/assistant-actions.md.
"""

from __future__ import annotations

import copy
import importlib
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from django.conf import settings
from django.http import QueryDict

from apps.infra.project_app.services.grades import lowest

logger = logging.getLogger(__name__)

_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
#: The most characters of one action result given back to the model.
MAX_RESULT_CHARS = 2400
#: A top-level string this short is kept whole while a result is cut.
TOP_LEVEL_TEXT_CHARS = 600


@dataclass
class ActionContext:
    """Who asks, from which page, about which of their projects."""

    request: Any
    user: Any
    project: Any = None
    page: str = ""
    #: Groups the logged steps of one user message (models.AssistantStep).
    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    #: The project the page named ("" = none). Set while ``project`` is None,
    #: it was named but is not one the user can reach.
    requested_project: str = ""
    #: The highest material grade the AI serving this turn may receive
    #: (``project_app.services.grades``); an operation naming a project file
    #: graded higher is refused before it runs (``app_operations``). The lowest
    #: unless said, here and in the prompt builders: forgetting it opens nothing.
    clearance: str = field(default_factory=lowest)
    #: That AI's label, named when a material is refused.
    destination: str = ""
    #: Characters of one tool result the serving AI reads
    #: (``AssistantDestination.result_budget``); None = the deployment's
    #: default. A long read (``skill_reader``) comes in parts of this size.
    result_budget: int | None = None
    #: That AI's context size in tokens (0 = unknown; skill_budget.py).
    context_tokens: int = 0

    #: Tells the pane what the running step does (``step_progress``); None =
    #: nobody watches. An operation finds it on its request.
    report_step: Callable[[str], None] | None = None
    #: What a question to an AI with a small limit asks for and what was done
    #: (``small_tools.request.SmallTurn``); None = any other AI.
    small: Any = None
    #: The same for any other AI: the message's words and files, for the whole steps
    #: it may call (``tool_search``). The AI words the answer itself.
    asked: Any = None

    @property
    def project_ref(self) -> str:
        """``owner/slug`` of the selected project, or ""."""
        if self.project is None:
            return ""
        return f"{self.project.owner.username}/{self.project.slug}"


@dataclass
class ActionResult:
    """What the model is told, and optionally a page the pane opens."""

    data: dict
    open_url: str = ""
    open_label: str = ""
    #: A same-site page showing the result, linked in the pane (not opened).
    link_url: str = ""
    #: The project's files the step created, modified or deleted
    #: (``file_changes.FileChange``, step_runner).
    changed: tuple = ()
    #: The SciTeX lint of the code files it changed, where it ran
    #: (lint_feedback.LintReport); None = not linted.
    lint: Any = None
    #: This result's own allowance in characters (a skill page,
    #: skill_budget.page_budget); None = the destination's.
    result_chars: int | None = None
    #: Pictures of the project the step made, shown under its tag.
    pictures: tuple = ()
    #: Shown to the user after the answer, and not told to the model: what holds
    #: the user's own material that this AI may not receive (``small_tools``).
    for_user: str = ""

    @property
    def ok(self) -> bool:
        return self.data.get("ok") is not False

    def for_model(self, budget: int | None = None) -> str:
        """The result as the model reads it, within its own allowance, else
        *budget* characters (the serving destination's, else
        SCITEX_HUB_ASSISTANT_RESULT_CHARS)."""
        payload = dict(self.data)
        if self.open_url:
            payload["opened_for_user"] = self.open_label or self.open_url
        return compact_json(payload, self.result_chars or budget or max_result_chars())


def max_result_chars() -> int:
    """The most characters of one action result given back to the model."""
    try:
        value = int(getattr(settings, "SCITEX_HUB_ASSISTANT_RESULT_CHARS", 0))
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else MAX_RESULT_CHARS


def _shrink(value, items: int, chars: int):
    """Long lists keep their first and last items with a count of those left
    out between (a monthly series keeps its newest months); long strings
    keep ``chars``."""
    if isinstance(value, dict):
        return {k: _shrink(v, items, chars) for k, v in value.items()}
    if isinstance(value, list):
        if len(value) <= items:
            return [_shrink(v, items, chars) for v in value]
        tail = max(1, items // 2)
        head = items - tail
        return [
            *(_shrink(v, items, chars) for v in value[:head]),
            f"... {len(value) - items} of {len(value)} items not shown ...",
            *(_shrink(v, items, chars) for v in value[len(value) - tail :]),
        ]
    if isinstance(value, str) and len(value) > chars:
        return value[:chars] + "..."
    return value


def compact_json(payload: dict, budget: int) -> str:
    """JSON of ``payload`` within ``budget`` characters, still valid JSON.

    A large result (a search listing dozens of documents) is summarised by
    keeping the first items of each list and the start of each long string,
    tighter until it fits; only as a last resort is the structure dropped.
    Every character sent back costs provider tokens on the next round, and a
    provider's per-minute token limit is what failed turns after a tool on dev.
    """
    text = json.dumps(payload, ensure_ascii=False, default=str)
    # A short top-level text is the result in words (SERI's ``in_words``, a
    # ``message``): it stays whole while the nested detail is cut.
    summary = {
        k: v
        for k, v in payload.items()
        if isinstance(v, str) and len(v) <= TOP_LEVEL_TEXT_CHARS
    }
    for items, chars in ((10, 400), (5, 200), (3, 120), (1, 80)):
        if len(text) <= budget:
            return text
        shrunk = {
            k: summary.get(k, _shrink(v, items, chars)) for k, v in payload.items()
        }
        text = json.dumps(shrunk, ensure_ascii=False, default=str)
    if len(text) <= budget:
        return text
    head = {k: payload[k] for k in ("ok", "status", "error") if k in payload}
    for k, v in summary.items():
        if len(json.dumps({**head, k: v}, ensure_ascii=False)) <= budget // 2:
            head[k] = v
    head["truncated"] = True
    # What is left after the head and the two keys, halved: escaping at most
    # doubles a character, so the result stays within the budget.
    room = budget - len(json.dumps(head, ensure_ascii=False)) - 60
    head["start"] = text[: max(0, room // 2)]
    return json.dumps(head, ensure_ascii=False, default=str)


@dataclass(frozen=True)
class AssistantAction:
    """One action: a tool name, what it does, its arguments and its runner."""

    name: str
    app: str
    title: str
    description: str
    run: Callable[[ActionContext, dict], ActionResult]
    parameters: dict = field(
        default_factory=lambda: {"type": "object", "properties": {}, "required": []}
    )
    needs_project: bool = True
    #: Changes the selected project: offered only to users who may edit it.
    needs_edit: bool = False
    #: Deletes or overwrites the user's data: run only after the user confirms.
    destructive: bool = False
    #: Makes something visible to others or is hard to undo (publish, submit,
    #: send ...): also run only after the user confirms (rehearsal 5: a
    #: question 「公開？」 was taken as a yes).
    exposing: bool = False
    #: Makes something visible to others only with some arguments (a project
    #: created as public): whether these do. None = never by its arguments.
    exposes_with: Callable[[dict], bool] | None = None

    @property
    def needs_confirmation(self) -> bool:
        return self.destructive or self.exposing

    def exposed_by(self, arguments: object) -> bool:
        """Whether these arguments make something visible to others."""
        return (
            self.exposes_with is not None
            and isinstance(arguments, dict)
            and self.exposes_with(arguments)
        )

    def asks_first(self, arguments: object) -> bool:
        """Whether this call waits for the user's Confirm."""
        return self.needs_confirmation or self.exposed_by(arguments)

    #: The full summary, shown on hover of the step tag ("" = the title).
    summary: str = ""
    #: The scitex.apis package and operation id an app operation runs ("" otherwise).
    package: str = ""
    operation: str = ""
    #: What the operation does: an app operation's verb (``set-grade``), a
    #: container tool's confirmed word. It picks the confirm card's question
    #: (turn_texts.CONFIRM_QUESTION_BY_VERB); "" for an action declared in Python.
    verb: str = ""
    #: The confirm card's own question, asked when the card is made (what
    #: would go, what stays), in the active language; None = by the verb.
    question: Callable[[], str] | None = None
    #: How long the action may legitimately take (seconds); None = the Hub's
    #: step limit. Longer waits are capped by
    #: SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS (step_runner.step_limit).
    timeout_seconds: int | None = None
    #: A container tool's linter: ``(ctx, [path, ...]) -> LintReport``, run
    #: where the tool ran on the code files it changed (lint_feedback). Its
    #: presence marks a tool that runs code in the user's SciTeX Workspace,
    #: so code in its arguments is checked before it runs (scitex_way).
    workspace_lint: Callable | None = None
    #: A SciTeX tool run in the user's container (:mod:`.container_operations`):
    #: offered by relevance within the destination's budget (:mod:`.tool_budget`),
    #: unlike the page's own actions.
    container: bool = False
    #: What it is about, needs, makes, changes and costs (``hub_api.tool_facts``);
    #: None = derived from the operation or the name.
    facts: Any = None
    #: The definition sent, where it must be the same on every page
    #: (``tool_search``); None = made of the fields above.
    definition: dict | None = None

    def tool(self) -> dict:
        """The OpenAI-style tool definition the model sees."""
        if self.definition is not None:
            return self.definition
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": f"{self.app}: {self.title}. {self.description}",
                "parameters": self.parameters,
            },
        }


def _load(module_name: str) -> list[AssistantAction]:
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        logger.warning("assistant actions module %s is not importable", module_name)
        return []
    actions = getattr(module, "ACTIONS", ())
    return [
        a for a in actions if isinstance(a, AssistantAction) and _NAME.match(a.name)
    ]


def registered_actions() -> list[AssistantAction]:
    """Every action of every listed module; a duplicated name keeps the first."""
    found: dict[str, AssistantAction] = {}
    for module_name in getattr(settings, "SCITEX_HUB_ASSISTANT_ACTION_MODULES", ()):
        for action in _load(module_name):
            found.setdefault(action.name, action)
    return list(found.values())


def candidate_actions(ctx: ActionContext) -> list[AssistantAction]:
    """Every action this page could offer, before the project/permission gates.

    On an opted-in app page, that app's own operations (``scitex.apis``,
    :mod:`.app_operations`): they already wrap whatever runs behind them
    (Writer, Live Paper), and users should meet the app's own steps, not its
    components (CEO, 2026-12-17). Elsewhere, the listed modules' actions. On
    every page, the Hub's own operations, exactly as hosted MCP serves them
    (:mod:`.hub_operations`), reading and searching the web
    (:mod:`.web_operations`), and the shared SciTeX operations the page's app
    may use (:mod:`.shared_operations`). Last, the SciTeX tools the page's
    app may use run in the user's Apptainer container for the selected
    project (:mod:`.container_operations`; off unless
    ``SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED``), so an operation the
    Hub serves itself keeps its name. Deleting a file and resetting the project come
    from :mod:`.project_operations` first (the first of a name wins): their
    gates, and the user's Confirm that fills the reset's ``confirm``, are
    theirs, and :mod:`.hub_operations` never offers them. ``skill_read``
    (:mod:`.skill_reader`) on a page whose app ships a SKILL, or where figure
    tools are offered (then FigRecipe's skill is read too).
    """
    from .app_operations import operation_actions
    from .container_operations import FIGURE_GROUPS, container_actions
    from .hub_operations import hub_actions
    from .project_operations import project_actions
    from .shared_operations import shared_actions
    from .skill_reader import skill_actions
    from .web_operations import web_actions

    containers = container_actions(ctx)
    figures = any(a.package in FIGURE_GROUPS for a in containers)
    found: dict[str, AssistantAction] = {}
    for action in [
        *project_actions(ctx),
        *(operation_actions(ctx) or registered_actions()),
        *hub_actions(ctx),
        *web_actions(ctx),
        *shared_actions(ctx),
        *skill_actions(ctx, figures=figures),
        *containers,
    ]:
        found.setdefault(action.name, action)
    return list(found.values())


def toolset_for(ctx: ActionContext, *, tools: bool = True):
    """``(actions, unavailable)``: the tools usable now, and those left out.

    A tool is left out when the destination runs no tools, when it needs a
    project and none is selected (or the named one is not the user's or
    shared with them), when it works in the project and the user may only view
    it, or when the page's app has not been enabled for the pane. Each is
    reported (:mod:`.availability`), never dropped silently.
    """
    from . import availability as av
    from .app_operations import gated_operation_titles

    candidates = candidate_actions(ctx)
    left_out = [(av.APP_NOT_ENABLED, t) for t in gated_operation_titles(ctx)]
    if not tools:
        left_out = [(av.MODEL_WITHOUT_TOOLS, a.title) for a in candidates] + left_out
        return [], av.grouped(left_out)
    # No edit rights unless the project says so (``Project.can_edit``).
    may_edit = getattr(ctx.project, "can_edit", None)
    can_edit = callable(may_edit) and bool(may_edit(ctx.user))
    kept = []
    for action in candidates:
        if action.needs_project and ctx.project is None:
            reason = (
                av.PROJECT_NOT_ACCESSIBLE if ctx.requested_project else av.NO_PROJECT
            )
        elif (action.needs_edit or action.needs_project) and not can_edit:
            # The four roles (operator, 2026-12-24): the AI works in a project from
            # the right to edit on. Who may view it looks at its pages and files.
            reason = av.READ_ONLY
        else:
            kept.append(action)
            continue
        left_out.append((reason, action.title))
    return kept, av.grouped(left_out)


def actions_for(ctx: ActionContext) -> list[AssistantAction]:
    """The actions usable now (:func:`toolset_for` without the report)."""
    return toolset_for(ctx)[0]


def stopped_midway(what: str) -> str:
    """What the model reads when a step broke off with an error of our own."""
    return (
        f"This step stopped with an internal error ({what}). Part of it may have "
        "been done already. Tell the user that it failed and why, as far as this "
        "says, and look at what is there before you try it again."
    )


def run_action(
    action: AssistantAction, ctx: ActionContext, arguments: object
) -> ActionResult:
    """Run one action; any failure becomes a short result the model can report."""
    if not isinstance(arguments, dict):
        return ActionResult({"ok": False, "error": "Arguments must be an object."})
    if action.needs_project and ctx.project is None:
        return ActionResult({"ok": False, "error": "No project is selected."})
    try:
        return action.run(ctx, arguments)
    except Exception as exc:  # noqa: BLE001 - the model gets the kind, the log the rest
        logger.exception("assistant action %s failed", action.name)
        # The kind only: a message can quote a path, an address or a key.
        return ActionResult(
            {"ok": False, "error": stopped_midway(type(exc).__name__)}
        )


def call_view(
    ctx: ActionContext, view, *, method: str, body: dict | None = None, **kwargs
):
    """Run an app's own view as the chat request's user; returns (status, json)."""
    request = copy.copy(ctx.request)
    request.META = ctx.request.META.copy()
    request.method = method
    request.GET = QueryDict(mutable=True)
    request._body = json.dumps(body or {}).encode()
    request.META["CONTENT_TYPE"] = "application/json"
    request.__dict__.pop("headers", None)
    response = view(request, **kwargs)
    try:
        data = json.loads(response.content.decode("utf-8"))
    except (ValueError, AttributeError):
        data = {}
    return response.status_code, data if isinstance(data, dict) else {}


def resolve_project(user, project_ref: object):
    """The project ``project_ref`` names, if ``user`` owns or collaborates on it.

    Every identifier the Hub hands out is accepted (``owner/slug``,
    ``owner~slug``, ``prj_<hex>``, a bare slug for the user's own project),
    with the Hub's one access rule
    (:func:`~apps.infra.project_app.services.project_scope.find_accessible_project`).
    The pane used to accept only the user's own ``slug``, so a collaborator,
    or a page naming its project another way, got no project tools at all.
    """
    if not isinstance(project_ref, str) or len(project_ref) > 255:
        return None
    from apps.infra.project_app.services.project_scope import find_accessible_project

    return find_accessible_project(user, project_ref)


def is_safe_open_url(url: object) -> bool:
    """Only a same-site app path may be opened for the user."""
    return (
        isinstance(url, str)
        and url.startswith("/apps/")
        and "//" not in url
        and "\\" not in url
        and not any(ch.isspace() or ord(ch) < 32 for ch in url)
    )


# EOF
