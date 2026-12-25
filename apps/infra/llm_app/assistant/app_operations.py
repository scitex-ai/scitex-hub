"""The current app's ``scitex.apis`` operations, offered to the assistant as actions.

CEO, 2026-12-16: on an app page (for example SERI) the pane runs that app's
steps for the selected project by conversation. Those steps are the
operations the app already declares through scitex-sdk's ``scitex.apis``
entry point, which the Hub serves as REST under ``/api/v1/<package>/`` and as
hosted MCP tools. Nothing here is app-specific:

* **Which app.** The page's ``/apps/<package>/`` segment, when the deployment
  opts the package in (``SCITEX_HUB_CHAT_PROJECT_API_PACKAGES``) and the SDK
  admits its plugin (trusted distribution + ``SCITEX_API_ENABLED_OPERATIONS``,
  exactly the set REST and hosted MCP serve).
* **Which operations.** The project-scoped ones, with the SDK's own MCP tool
  name, description and input schema; ``project`` is filled in by the Hub with
  the pane's selected project, never chosen by the model.
* **Whose authority.** Each call runs the SDK's ordinary REST view with the
  chat request's session: the Hub's caller hook, project authorization, CSRF,
  scopes, rate limits, idempotency and metering are the REST endpoint's own.
* **Destructive ones.** A verb in ``SCITEX_HUB_ASSISTANT_CONFIRM_VERBS``
  (delete, remove, purge, reset, restore, ...) is marked ``destructive``; the
  turn asks the user before running it (:mod:`.turn`).
* **Graded materials.** An app operation whose arguments name a project file
  or folder graded above the turn's clearance is refused before it runs
  (:mod:`.grade_gate`, ``project_app.services.grades``).
* **Long ones.** The operation's own ``compute_cost`` (scitex-sdk
  ``ApiOperation``: light, standard, heavy) says how long the pane waits for
  it (:data:`TIMEOUT_BY_COMPUTE_COST`, :func:`operation_timeout`).
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
from functools import partial
from urllib.parse import quote

from django.conf import settings
from django.http import QueryDict

from apps.infra.hub_api._faults import SERVER, fault_of, told

from . import grade_gate
from .actions import (
    ActionContext,
    ActionResult,
    AssistantAction,
    is_safe_open_url,
    stopped_midway,
)
from .step_progress import REQUEST_ATTRIBUTE

logger = logging.getLogger(__name__)

#: Verbs that delete or overwrite data: the user confirms before they run.
DEFAULT_CONFIRM_VERBS = frozenset(
    {
        "delete",
        "remove",
        "purge",
        "clean",
        "archive",
        "revoke",
        "reset",
        "restore",
        "rollback",
        "uninstall",
    }
)


#: Verbs whose result others can see, or that are hard to undo: the pane asks
#: before running them. ``SCITEX_HUB_ASSISTANT_EXPOSING_VERBS`` overrides.
DEFAULT_EXPOSING_VERBS = frozenset(
    {"publish", "submit", "send", "share", "deploy", "release"}
)


#: Verbs that decide which AI may receive a material. The user is always asked;
#: no setting turns this off.
GRADING_VERBS = frozenset({"set-grade", "grade"})


def exposing_verbs() -> frozenset[str]:
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_EXPOSING_VERBS", ())
    chosen = frozenset(configured) if configured else DEFAULT_EXPOSING_VERBS
    return chosen | GRADING_VERBS


def confirm_verbs() -> frozenset[str]:
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_CONFIRM_VERBS", ())
    return frozenset(configured) if configured else DEFAULT_CONFIRM_VERBS


#: Seconds the pane waits for an operation of each ``compute_cost``. ``light``
#: (the SDK's default) waits the Hub's step limit; ``heavy`` the Hub's longest
#: (SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS caps every value).
TIMEOUT_BY_COMPUTE_COST = {"light": None, "standard": 300, "heavy": 600}


def operation_timeout(op) -> int | None:
    """The wait an operation declares through its ``compute_cost``."""
    return TIMEOUT_BY_COMPUTE_COST.get(getattr(op, "compute_cost", "light"))


def page_package(page: str) -> str:
    """``seri`` for ``/apps/seri/...``; "" for any other page."""
    segments = (page or "").partition("?")[0].split("/")
    if len(segments) >= 3 and segments[:2] == ["", "apps"]:
        return segments[2]
    return ""


#: Characters of an operation's description sent with its tool (each round
#: re-sends every tool; Groq's per-minute limit counts them). The parameters
#: schema is sent whole.
DEFAULT_TOOL_DESCRIPTION_CHARS = 400


def brief(text: str, limit: int | None = None) -> str:
    """``text`` cut to whole sentences within the tool-description budget."""
    if limit is None:
        limit = int(
            getattr(
                settings,
                "SCITEX_HUB_ASSISTANT_TOOL_DESCRIPTION_CHARS",
                DEFAULT_TOOL_DESCRIPTION_CHARS,
            )
        )
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    head = text[:limit]
    ends = [head.rfind(mark) for mark in ("。", ". ", ".\n")]
    cut = max(ends)
    return (head[: cut + 1] if cut > limit // 3 else head.rstrip() + "…").strip()


def operation_actions(ctx: ActionContext) -> list[AssistantAction]:
    """The opted-in current app's project operations.

    Offered whether or not a project is selected: they need one
    (``needs_project``), and :func:`.actions.toolset_for` tells the model and
    the user when that leaves them out, instead of dropping them silently.
    """
    package = page_package(ctx.page)
    if not package or package not in settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES:
        return []
    from scitex_sdk.app.api_serve import admitted_plugins

    actions = []
    for ref, plugin in admitted_plugins():
        if ref.name != package:
            continue
        actions += plugin_actions(plugin, lambda op: op.project_scoped)
    return actions


def gated_operation_titles(ctx: ActionContext) -> list[str]:
    """The page app's project operations this site has not opted in for the pane.

    The app serves them (REST, hosted MCP), but its package is not in
    ``SCITEX_HUB_CHAT_PROJECT_API_PACKAGES``: the pane says so.
    """
    package = page_package(ctx.page)
    if not package or package in settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES:
        return []
    from scitex_sdk.app.api_mcp import tool_specs
    from scitex_sdk.app.api_serve import admitted_plugins

    return [
        _first_sentence(spec.title)
        for ref, plugin in admitted_plugins()
        if ref.name == package
        for spec in tool_specs(plugin)
        if spec.operation.project_scoped
    ]


def plugin_actions(
    plugin, wanted, *, overwrite_verbs: frozenset = frozenset()
) -> list[AssistantAction]:
    """Each served operation of ``plugin`` that ``wanted(op)`` accepts, as an action.

    A project-scoped operation runs for the pane's selected project (the
    model never names it); a writing one needs edit rights on that project.
    ``overwrite_verbs`` are confirmed like the deleting ones.
    """
    from scitex_sdk.app.api_mcp import tool_specs
    from scitex_sdk.app.api_serve import operation_of, operation_view

    destructive = confirm_verbs() | overwrite_verbs
    exposing = exposing_verbs()
    routes = {operation_of(plugin, r).operation_id: r for r in plugin.routes}
    actions = []
    for spec in tool_specs(plugin):
        op = spec.operation
        if op.operation_id not in routes or not wanted(op):
            continue
        view = told(operation_view(plugin, routes[op.operation_id]), plugin.id)
        actions.append(
            AssistantAction(
                name=spec.name,
                app=plugin.title or plugin.id,
                title=_first_sentence(spec.title),
                description=brief(spec.description),
                parameters=(
                    _without_project(spec.input_schema)
                    if op.project_scoped
                    else spec.input_schema
                ),
                run=partial(run_operation, op, view),
                needs_project=bool(op.project_scoped),
                needs_edit=bool(op.project_scoped) and op.access == "write",
                destructive=op.verb in destructive,
                exposing=op.verb in exposing and op.verb not in destructive,
                summary=spec.title,
                package=op.package,
                operation=op.operation_id,
                verb=op.verb,
                timeout_seconds=operation_timeout(op),
            )
        )
    return actions


#: The most welcome cards one app page shows.
MAX_STARTERS = 4


def _first_sentence(text: str) -> str:
    """The short title of a summary: the text before the first 「。」 or ". ".

    「p.44 経済指標を一括で作る。One call for ...」 -> 「p.44 経済指標を一括で作る」;
    a period inside a token ("p.44") does not end the sentence.
    """
    sentence = re.split(r"。|\.(?:\s|$)", (text or "").strip(), maxsplit=1)[0]
    return sentence.strip() or (text or "").strip()


#: Where a verb sits in a project's lifecycle: find things, bring them in,
#: make something from them, put it out, look back. Unknown verbs are "make".
STAGE_OF_VERB = {
    **dict.fromkeys(("find", "list", "get", "describe", "inspect"), 0),
    **dict.fromkeys(
        (
            "register",
            "import",
            "upload",
            "fetch",
            "download",
            "add",
            "create",
            "run",
            "init",
            "load",
        ),
        1,
    ),
    **dict.fromkeys(
        (
            "extract",
            "generate",
            "write",
            "build",
            "render",
            "convert",
            "compile",
            "update",
            "parse",
        ),
        2,
    ),
    **dict.fromkeys(
        ("publish", "submit", "export", "deploy", "ship", "validate", "send"), 3
    ),
    **dict.fromkeys(("summary", "audit", "benchmark", "diff"), 4),
}
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
#: Verbs of an operation that makes the app's whole result in one call
#: ("build the issue's article"): offered first until the project has one.
TASK_VERBS = ("build",)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"。|\.(?:\s|$)", (text or "").strip())
    return [s.strip() for s in parts if s.strip()]


def operation_name(op) -> str:
    """A plain name from the operation itself: "Articles: status"."""
    resource = str(getattr(op, "resource", "") or "").replace("-", " ").strip()
    verb = str(getattr(op, "verb", "") or "").replace("-", " ").strip()
    if not resource:
        return verb.capitalize()
    return f"{resource.capitalize()}: {verb}" if verb else resource.capitalize()


def localized_title(summary: str, language: str, fallback: str = "") -> str:
    """A card title: the summary's FIRST sentence when it is in the user's
    language, else ``fallback`` (the operation's own name).

    The first sentence is the operation's title by convention
    (「公開統計を探す。Find ...」); later sentences describe it for the AI
    ("call it once per question ...") and are never shown as a title
    (zero-knowledge proof, 2026-12-17).
    """
    sentences = _sentences(summary)
    if not sentences:
        return fallback
    want_cjk = language == "ja"
    chosen = sentences[0]
    if bool(_CJK.search(chosen)) != want_cjk and fallback:
        return fallback
    if len(chosen) > 60:
        cut = chosen[:60].rsplit(" ", 1)[0] if " " in chosen[:60] else chosen[:60]
        chosen = cut.rstrip(",;:") + "…"
    return chosen


def _done_verbs(package: str, user, project_ref: str) -> list[str]:
    """Verbs of this app's operations that ran ``ok`` for the project in the pane."""
    if user is None or not project_ref:
        return []
    from apps.infra.llm_app.models import AssistantStep

    prefix = package.replace("-", "_") + "_"
    names = AssistantStep.objects.filter(
        user=user,
        project_ref=project_ref,
        kind=AssistantStep.KIND_ACTION,
        status="ok",
        name__startswith=prefix,
    ).values_list("name", flat=True)
    return [name.rsplit("_", 1)[-1] for name in names]


def _done_stage(package: str, user, project_ref: str) -> int | None:
    """The furthest lifecycle stage this project reached with this app's
    operations through the pane (``AssistantStep``), or None if none ran."""
    stages = [STAGE_OF_VERB.get(v, 2) for v in _done_verbs(package, user, project_ref)]
    return max(stages) if stages else None


def _may_ask_for_steps(user, project_ref: str) -> bool:
    """Whether the pane may run steps for *user* in this project (as in
    ``actions.toolset_for``): not in one they may only view or comment."""
    if user is None or not project_ref:
        return True
    from apps.infra.project_app.services.project_scope import find_accessible_project

    project = find_accessible_project(user, project_ref)
    return project is None or bool(project.can_edit(user))


def operation_starters(
    page: str, language: str | None = None, user=None, project_ref: str = ""
) -> list[dict]:
    """Welcome suggestions for an opted-in app page, derived from its operations.

    Nothing app-written but the operations themselves (CEO, 2026-12-17: the
    pane is a shared component). One card per project operation that needs no
    item id: its summary's sentence in the user's language as the title, and a
    request to run it as the prompt. Cards are ranked by the project's state:
    with nothing run yet, finding and bringing in data comes first; once a
    stage was reached through the pane, the next stage comes first (drafts
    made -> publish/validate). Only the page's own app is ever mentioned.
    """
    package = page_package(page)
    if not package or package not in settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES:
        return []
    if not _may_ask_for_steps(user, project_ref):
        return []
    from django.utils import translation
    from django.utils.translation import gettext as _
    from scitex_sdk.app.api_mcp import tool_specs
    from scitex_sdk.app.api_ops import operations
    from scitex_sdk.app.api_serve import admitted_plugins

    language = (language or translation.get_language() or "en").split("-")[0]
    verbs = _done_verbs(package, user, project_ref)
    stages = [STAGE_OF_VERB.get(v, 2) for v in verbs]
    target = min(max(stages) + 1, 4) if stages else 0
    # Until the app's one-call task has made the project's result, it leads.
    task_first = not any(v in TASK_VERBS for v in verbs)
    ranked = []
    for ref, plugin in admitted_plugins():
        if ref.name != package:
            continue
        served = {spec.operation.operation_id for spec in tool_specs(plugin)}
        for order, op in enumerate(operations(plugin)):
            if not op.project_scoped or op.is_item or op.operation_id not in served:
                continue
            title = localized_title(
                op.summary or "", language, fallback=operation_name(op)
            )
            stage = STAGE_OF_VERB.get(op.verb, 2)
            lead = 0 if task_first and op.verb in TASK_VERBS else 1
            ranked.append((lead, abs(stage - target), stage < target, order, op, title))
    ranked.sort(key=lambda row: row[:4])
    cards = []
    with translation.override(language):
        for *_rank, op, title in ranked[:MAX_STARTERS]:
            cards.append(
                {
                    "id": op.operation_id,
                    "title": title[:120],
                    "description": "",
                    "prompt": _("Please do this for the selected project: %(task)s")
                    % {"task": title},
                }
            )
    return cards


def _without_project(schema: dict) -> dict:
    """The tool's schema minus ``project``: the Hub supplies the selected one."""
    return {
        **schema,
        "properties": {
            k: v for k, v in schema.get("properties", {}).items() if k != "project"
        },
        "required": [k for k in schema.get("required", []) if k != "project"],
    }


def _idempotency_key(ctx: ActionContext, op, params: dict, identifiers: dict) -> str:
    """Stable per chat request and call, so a retried turn replays, not repeats."""
    seed = ctx.request.headers.get("Idempotency-Key", "") or ctx.turn_id
    payload = json.dumps(
        [seed, op.operation_id, identifiers, params], sort_keys=True, default=str
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def run_operation(op, view, ctx: ActionContext, arguments: dict) -> ActionResult:
    """Call the operation's REST view as the asking user; a short result back."""
    params = {k: v for k, v in arguments.items() if k != "project"}
    refused = grade_gate.regrade_refusal(ctx, op, params) or grade_gate.refusal(
        ctx, op, params
    )
    if refused is not None:
        # A named material is graded above what the turn's AI may receive.
        return ActionResult(grade_gate.refused_result(refused))
    if op.project_scoped:
        params["project"] = ctx.project_ref
    identifiers = {}
    path = op.url
    if op.id_param:
        item = params.pop(op.id_param, None)
        if not isinstance(item, str) or not item or len(item) > 255:
            return ActionResult({"ok": False, "error": f"{op.id_param} is required."})
        identifiers[op.id_param] = item
        path = path.replace("{" + op.id_param + "}", quote(item, safe=""))

    request = copy.copy(ctx.request)
    request.META = ctx.request.META.copy()
    setattr(request, REQUEST_ATTRIBUTE, ctx.report_step)
    request.method = op.method
    # The operation's own path, so host hooks that read it (app visibility,
    # metering) see the REST call, not the chat endpoint.
    request.path = request.path_info = request.META["PATH_INFO"] = path
    request.GET = QueryDict(mutable=True)
    if op.method == "GET":
        for key, value in params.items():
            request.GET[key] = value if isinstance(value, str) else json.dumps(value)
        request._body = b""
    else:
        request._body = json.dumps(params, sort_keys=True).encode()
        request.META["CONTENT_TYPE"] = "application/json"
        request.content_type = "application/json"
    if op.access == "write":
        request.META["HTTP_IDEMPOTENCY_KEY"] = _idempotency_key(
            ctx, op, params, identifiers
        )
    request.__dict__.pop("headers", None)

    response = view(request, **identifiers)
    try:
        body = json.loads(response.content.decode("utf-8") or "{}")
    except (ValueError, AttributeError):
        body = {}
    body = body if isinstance(body, dict) else {}
    status = response.status_code
    if status >= 400:
        error = body.get("detail")
        if not error and status >= 500:
            logger.error("operation %s answered %s, no reason", op.operation_id, status)
            error = stopped_midway(f"{status}, the app gave no reason")
        error = error or body.get("title") or "The operation failed."
        answer = {"ok": False, "status": status, "error": str(error)}
        problem = {"code": "", **body, "status": status}
        if fault_of(problem) == SERVER:
            from django.utils.translation import gettext as _

            # The user reads it, and the model passes it on: in the user's words.
            said = _(
                "This was not done because of a fault on our side. "
                "Nothing was charged."
            )
            if "charged" in body and body["charged"] is None:
                # Its price could not be given back (hub_api._faults): no promise.
                said = _(
                    "This was a fault on our side. "
                    "We are checking whether anything was charged."
                )
            answer["error"] = f"{said} {error}"
        said_by = ("fault", "charged", "charged_usd", "retryable")
        answer |= {name: body[name] for name in said_by if name in body}
        return ActionResult(answer)
    data = body.get("data", body.get("job", body))
    return ActionResult(
        {"ok": True, "status": status, "data": data}, link_url=result_link(data)
    )


#: Keys of an operation's result that may hold the page or file it made.
_LINK_KEYS = ("url", "pdf", "pdf_url", "html_url", "page_url", "view_url", "href")


def result_link(data) -> str:
    """The same-site ``/apps/`` link an operation returned, or "".

    ``url`` first, then the usual keys of a made file or page (``pdf``,
    ``*_url``), so the pane can show the result as a link whatever the app
    called it.
    """
    if not isinstance(data, dict):
        return ""
    keys = [*_LINK_KEYS, *sorted(k for k in data if str(k).endswith("_url"))]
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and is_safe_open_url(value):
            return value
    return ""


# EOF
