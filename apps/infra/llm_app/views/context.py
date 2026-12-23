"""
Web app context API for AI agents.

Exposes the same context that terminal agents get via SKILL.md,
but as a queryable HTTP endpoint. Called by scitex_hub MCP tools
(onsite_get_context, onsite_ui_action).
"""

import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from apps.infra.llm_app.skills import (
    build_aggregated_context,
    get_all_skills,
    get_skill_for_page,
)
from apps.infra.llm_app.views.skills import _serialize_skill
from apps.infra.project_app.services.failed_answer import (
    INCOMPLETE_REQUEST,
    UNREADABLE_REQUEST,
    told,
)

logger = logging.getLogger(__name__)

#: Told to the agent that sent the steps; it does not learn the answer.
ASKS_FIRST = (
    "Sent, not done: a click or a fill waits until the user agrees in the page. "
    "The steps after a refusal are not run."
)


@login_required
@require_http_methods(["GET"])
def api_get_context(request):
    """Return aggregated web app context for AI agents.

    Query params:
        page: Current page URL (e.g. /writer/)
    """
    page = request.GET.get("page", "")

    active_skill = get_skill_for_page(page) if page else None
    all_skills = get_all_skills()

    return JsonResponse(
        {
            "success": True,
            "username": request.user.username,
            "page": page,
            "active_skill": _serialize_skill(active_skill) if active_skill else None,
            "all_skills": {n: _serialize_skill(s) for n, s in all_skills.items()},
            "available_actions": [
                "navigate",
                "highlight",
                "click",
                "fill",
                "scroll",
                "clear",
            ],
            "media_rendering": [
                "png",
                "jpg",
                "svg",
                "gif",
                "csv",
                "tsv",
                "pdf",
                "mmd",
            ],
            "aggregated_context": build_aggregated_context(),
        }
    )


@login_required
@require_http_methods(["POST"])
async def api_ui_action(request):
    """Relay UI action to the user's browser via WebSocket.

    The browser runs the steps: those that only show something at once, a
    click or a fill after the user agreed to it there.

    POST body: {"steps": [...], "delay_ms": 900}
    """
    from channels.layers import get_channel_layer

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400)

    steps = data.get("steps", [])
    if not steps:
        return JsonResponse({"success": False, "error": INCOMPLETE_REQUEST}, status=400)

    from ..relay_groups import relay_group_for

    delay_ms = data.get("delay_ms", 900)
    # MUST match PageStepsConsumer.connect exactly — a group_send to a group
    # nobody joined is NOT an error, so any drift here fails silently.
    group_name = relay_group_for(request.user)

    try:
        channel_layer = get_channel_layer()
        await channel_layer.group_send(
            group_name,
            {
                "type": "ui_action",
                "steps": steps,
                "delay_ms": delay_ms,
            },
        )
        return JsonResponse(
            {"success": True, "steps_sent": len(steps), "note": ASKS_FIRST}
        )

    except Exception as e:
        logger.exception("api_ui_action failed")
        return JsonResponse({"success": False, "error": told(e)}, status=500)
