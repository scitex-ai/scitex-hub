"""Which AI destination a chat request goes to, and the answers when it cannot.

A managed deployment lists its destinations (``assistant.destinations``); the
user picks one in the pane and the request names it by id. Otherwise the
destination is the user's own provider connection or the funded route.
"""

from ipaddress import ip_address
from urllib.parse import urlsplit

from django.conf import settings
from django.http import JsonResponse
from django.utils.translation import gettext, gettext_lazy
from scitex_sdk.app import chat as sdk_chat

from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.funded_chat.config import load_funded_chat_config


def _chat_destination(service):
    """Bind the advertised destination to the provider snapshot used for dispatch."""
    user = getattr(service, "user", None)
    if destinations.managed_for(user):
        # The user's own default (``default_for``) when one is listed for them.
        entries = destinations.catalog(user)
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
    return destination, config, use_connection


def managed_entry(destination_id, user=None):
    """``(entry, None)`` for a destination listed for *user*, else ``(None, response)``."""
    entries = destinations.catalog(user)
    if not entries:
        return None, _destination_unavailable(user)
    for entry in entries:
        if entry.destination.matches(destination_id):
            return entry, None
    return None, _destination_changed()


def for_the_page(row: dict) -> dict:
    """*row* as a browser may see it.

    A public address says which provider gets the question. One inside our own
    network says nothing to the user and is nobody's business: it is left empty.
    """
    host = urlsplit(row.get("api_base") or "").hostname or ""
    try:
        public = ip_address(host).is_global
    except ValueError:
        public = "." in host and not host.endswith((".local", ".internal", ".lan"))
    return row if public else {**row, "api_base": ""}


def managed_listing(user=None) -> dict:
    """The destinations the pane offers *user*; the first is the default."""
    return {"destinations": [_listed(entry) for entry in destinations.catalog(user)]}


def _listed(entry) -> dict:
    """An entry for the pane; one that runs elsewhere says where the text goes."""
    row = for_the_page(entry.as_dict())
    if not row.get("api_base") or entry.self_hosted:
        return row
    return {**row, "note": outside_note(row["provider"])}


#: The name and country of the providers that may answer free messages.
_FREE_PROVIDERS = {
    "groq": ("Groq", gettext_lazy("USA")),
    "openai": ("OpenAI", gettext_lazy("USA")),
    "anthropic": ("Anthropic", gettext_lazy("USA")),
    "mistral": ("Mistral AI", gettext_lazy("France")),
}


def free_messages_label(provider: str, model: str) -> str:
    """The choice at the input: ``Free · gpt-oss-120b (Groq)``, no routing path."""
    name, _country = _FREE_PROVIDERS.get(provider, (provider, ""))
    return f"{gettext('Free')} · {model.rsplit('/', 1)[-1]} ({name})"


def outside_note(provider: str) -> str:
    """The same for a listed AI that does not run on this Hub's own machines."""
    name, country = _FREE_PROVIDERS.get(provider.lower(), (provider, ""))
    where = f"{name} ({country})" if country else name
    return gettext(
        "This AI runs outside SciTeX: your question, this conversation and what "
        "it reads in your project are sent to %(where)s."
    ) % {"where": where}


def visitor_question_note(provider: str) -> str:
    """The same for one question of a signed-out visitor: there is no conversation."""
    name, country = _FREE_PROVIDERS.get(provider, (provider, ""))
    where = f"{name} ({country})" if country else name
    return gettext("Your question is sent to %(where)s.") % {"where": where}


def free_messages_note(provider: str) -> str:
    """Where a free message goes, said at the input before anything is sent."""
    name, country = _FREE_PROVIDERS.get(provider, (provider, ""))
    if not country:
        return gettext(
            "Free messages are answered by an outside company: your question and "
            "this conversation are sent to %(name)s."
        ) % {
            "name": name
        }
    return gettext(
        "Free messages are answered by an outside company: your question and "
        "this conversation are sent to %(name)s (%(country)s). Pictures you attach "
        "are sent too. The contents of other files are not."
    ) % {"name": name, "country": country}


def _destination_unavailable(user=None, *, status: int = 503):
    detail = {"success": False, "error": "No approved AI destination is configured."}
    if destinations.managed_for(user):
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


def _destination_changed():
    return JsonResponse(
        {
            "success": False,
            "error": "AI destination changed. Review it before sending again.",
        },
        status=409,
    )


# EOF
