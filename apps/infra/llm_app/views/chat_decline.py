"""The pane's Cancel on a confirm card: the stored call is declined, unrun.

A destructive call waits as ``needs_confirmation`` (``assistant/turn.py``);
Confirm sends the next chat message with its token (``chat_managed.
_confirmed_call``). Cancel answers the same stored call the other way: it is
marked ``declined`` (so neither Confirm nor a reload's redrawn card can run
it) and nothing runs. No model is called.
"""

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import translation
from django.views.decorators.http import require_http_methods

from apps.infra.llm_app.assistant.turn_texts import decline_text

#: The status a declined call is left in (``AssistantStep.status``).
DECLINED = "declined"


def decline_call(user, token: object) -> bool:
    """Mark this user's call waiting on ``token`` as declined; True if it was.

    Claimed with one conditional update, as Confirm claims it: a call already
    confirmed (or declined) is left as it is.
    """
    from apps.infra.llm_app.models import AssistantStep

    if not isinstance(token, str) or not 16 <= len(token) <= 64:
        return False
    return bool(
        AssistantStep.objects.filter(
            user=user, confirm_token=token, status="needs_confirmation"
        ).update(status=DECLINED)
    )


@login_required
@require_http_methods(["POST"])
def api_decline_confirmation(request):
    """``{"token": ...}`` -> ``{"success", "declined", "text"}``; nothing runs.

    ``declined`` is false (409) when the call no longer waits: the pane says
    so instead of claiming a cancel.
    """
    try:
        data = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON"}, status=400)
    token = data.get("token") if isinstance(data, dict) else None
    declined = decline_call(request.user, token)
    return JsonResponse(
        {
            "success": declined,
            "declined": declined,
            "text": decline_text(declined, translation.get_language()),
        },
        status=200 if declined else 409,
    )


# EOF
