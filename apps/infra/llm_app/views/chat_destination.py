"""Which AI destination a chat request goes to, and the answers when it cannot.

A managed deployment lists its destinations (``assistant.destinations``); the
user picks one in the pane and the request names it by id. Otherwise the
destination is the user's own provider connection or the funded route.
"""

import uuid
from dataclasses import replace

from django.conf import settings
from django.http import JsonResponse
from django.utils.translation import gettext as _
from scitex_sdk.app import chat as sdk_chat

from apps.infra.llm_app.assistant import approval, destinations
from apps.infra.llm_app.funded_chat.config import load_funded_chat_config


def _chat_destination(service):
    """Bind the advertised destination to the provider snapshot used for dispatch."""
    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED:
        # The user's own default (``default_for``) when one is listed for them.
        entries = destinations.catalog(getattr(service, "user", None))
        if not entries:
            raise ValueError("No managed AI destination")
        return entries[0].destination, None, False

    config = None
    use_connection = bool(service.connection)
    if use_connection:
        if not service.llm_connection:
            raise ValueError("Missing AI connection settings")
        provider = service.connection.service
        model = service.llm_connection.default_model
    else:
        config = load_funded_chat_config()
        if not config.enabled:
            raise ValueError("Funded AI is disabled")
        provider, model = config.provider, config.model

    bases = getattr(settings, "SCITEX_HUB_AI_CHAT_ENDPOINTS", {})
    if not isinstance(bases, dict) or not isinstance(bases.get(provider), str):
        raise ValueError("Missing approved AI endpoint")
    destination = sdk_chat.ChatDestination(provider, model, bases[provider].rstrip("/"))
    if destinations.is_restricted(destination):
        raise ValueError("This model is only reached through the managed list")
    return destination, config, use_connection


def managed_entry(destination_id, user=None):
    """``(entry, None)`` for a destination listed for *user*, else ``(None, response)``."""
    for entry in destinations.configured_entries():
        if entry.destination.matches(destination_id) and entry.listed_for(user):
            if not entry.approved_for(user):
                return None, _approval_required()
    if (refused := no_ai_refusal(user)) is not None:
        return None, refused
    entries = destinations.catalog(user)
    if not entries:
        return None, _destination_unavailable()
    for entry in entries:
        if entry.destination.matches(destination_id):
            return entry, None
    return None, _destination_changed()


def no_ai_refusal(user, *, status: int = 403):
    """The answer to an account limited to approved AI that has none, else None.

    Without the managed list there is no destination to approve, so the
    person's own key and the funded messages are closed to such an account.
    """
    if not approval.only_approved(user):
        return None
    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED and destinations.catalog(user):
        return None
    return _refused(status, "approval_required", approval.no_ai_message())


def managed_turn_entry(data: dict, user):
    """``managed_entry`` for one chat request.

    A recording destination also needs ``record_notice_shown: true``: a page
    opened before recording was switched on, or a direct API client, gets the
    notice (409, the pane then reloads its destinations) and nothing is sent.
    """
    entry, refused = managed_entry(data.get("destination_id"), user)
    if entry is not None and entry.record_turns:
        if data.get("record_notice_shown") is not True:
            return None, _refused(409, "record_notice", destinations.record_notice())
        entry = replace(entry, turn_id=uuid.uuid4().hex)
    return entry, refused


def managed_listing(user=None) -> dict:
    """The destinations the pane offers *user*; the first is the default."""
    return {"destinations": [entry.as_dict() for entry in destinations.catalog(user)]}


def _destination_unavailable(*, status: int = 503):
    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED and (
        destinations.configuration_problem()
    ):
        return _refused(
            status,
            "configuration",
            _(
                "No AI can be used now: the list of AI models has a mistake "
                "that an administrator has to correct."
            ),
        )
    detail = {"success": False, "error": "No approved AI destination is configured."}
    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED:
        detail["error"] = (
            "The workspace AI destination is unavailable. Contact your administrator."
        )
        if planned := sdk_chat.planned_destination():
            detail["planned_destination"] = planned
    else:
        detail["settings_url"] = "/accounts/settings/ai-providers/"
    response = JsonResponse(detail, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _refused(status: int, category: str, message: str):
    return JsonResponse(
        {"success": False, "category": category, "error": message, "message": message},
        status=status,
    )


def _approval_required():
    return _refused(403, "approval_required", approval.not_approved_message())


def _destination_changed():
    return JsonResponse(
        {
            "success": False,
            "error": "AI destination changed. Review it before sending again.",
        },
        status=409,
    )


# EOF
