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
"""

from __future__ import annotations

import copy
import hashlib
import importlib
import json
import re
from functools import partial
from urllib.parse import quote

from django.conf import settings
from django.http import QueryDict

from .actions import ActionContext, ActionResult, AssistantAction, is_safe_open_url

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


def confirm_verbs() -> frozenset[str]:
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_CONFIRM_VERBS", ())
    return frozenset(configured) if configured else DEFAULT_CONFIRM_VERBS


def page_package(page: str) -> str:
    """``seri`` for ``/apps/seri/...``; "" for any other page."""
    segments = (page or "").partition("?")[0].split("/")
    if len(segments) >= 3 and segments[:2] == ["", "apps"]:
        return segments[2]
    return ""


def operation_actions(ctx: ActionContext) -> list[AssistantAction]:
    """The opted-in current app's project operations, for the selected project."""
    package = page_package(ctx.page)
    if (
        not package
        or ctx.project is None
        or package not in settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES
    ):
        return []
    from scitex_sdk.app.api_mcp import tool_specs
    from scitex_sdk.app.api_serve import admitted_plugins, operation_of, operation_view

    destructive = confirm_verbs()
    actions = []
    for ref, plugin in admitted_plugins():
        if ref.name != package:
            continue
        routes = {operation_of(plugin, r).operation_id: r for r in plugin.routes}
        for spec in tool_specs(plugin):
            op = spec.operation
            if not op.project_scoped or op.operation_id not in routes:
                continue
            view = operation_view(plugin, routes[op.operation_id])
            actions.append(
                AssistantAction(
                    name=spec.name,
                    app=plugin.title or plugin.id,
                    title=_first_sentence(spec.title),
                    description=spec.description,
                    parameters=_without_project(spec.input_schema),
                    run=partial(run_operation, op, view),
                    destructive=op.verb in destructive,
                    summary=spec.title,
                    package=op.package,
                    operation=op.operation_id,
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


def operation_starters(page: str, language: str | None = None) -> list[dict]:
    """Welcome cards for an opted-in app page, built from its operations.

    An app may declare localized starters beside its plugin descriptor:
    ``ASSISTANT_STARTERS = {"ja": [{"title": ..., "prompt": ..., "description":
    ...}], "en": [...]}`` in the module its ``scitex.apis`` entry point names
    (``seri._survey_api``). Otherwise each project operation that needs no item
    id becomes a card: its summary's first sentence as the title and a request
    to run it (in the user's language) as the prompt the card sends.
    """
    package = page_package(page)
    if not package or package not in settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES:
        return []
    from django.utils import translation
    from django.utils.translation import gettext as _
    from scitex_sdk.app.api_ops import operations
    from scitex_sdk.app.api_serve import admitted_plugins

    language = (language or translation.get_language() or "en").split("-")[0]
    cards: list[dict] = []
    for ref, plugin in admitted_plugins():
        if ref.name != package:
            continue
        module = importlib.import_module(ref.target.partition(":")[0])
        declared = getattr(module, "ASSISTANT_STARTERS", None)
        rows = declared.get(language) if isinstance(declared, dict) else None
        if rows:
            for i, row in enumerate(rows):
                if isinstance(row, dict) and row.get("title") and row.get("prompt"):
                    cards.append(
                        {
                            "id": f"{package}-starter-{i}",
                            "title": str(row["title"])[:120],
                            "description": str(row.get("description") or "")[:240],
                            "prompt": str(row["prompt"])[:500],
                        }
                    )
            continue
        with translation.override(language):
            for op in operations(plugin):
                if not op.project_scoped or op.is_item:
                    continue
                title = _first_sentence(op.summary or op.operation_id)
                cards.append(
                    {
                        "id": op.operation_id,
                        "title": title[:120],
                        "description": "",
                        "prompt": _("Please do this for the selected project: %(task)s")
                        % {"task": title},
                    }
                )
    return cards[:MAX_STARTERS]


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
        error = body.get("detail") or body.get("title") or "The operation failed."
        return ActionResult({"ok": False, "status": status, "error": str(error)})
    data = body.get("data", body.get("job", body))
    url = data.get("url") if isinstance(data, dict) else ""
    return ActionResult(
        {"ok": True, "status": status, "data": data},
        link_url=url if is_safe_open_url(url) else "",
    )


# EOF
