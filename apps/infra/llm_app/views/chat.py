import json
import threading
import uuid
from contextlib import aclosing
from dataclasses import dataclass
from functools import partial

from asgiref.sync import sync_to_async
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.utils.translation import gettext
from scitex_sdk.app import chat as sdk_chat

from apps.infra.project_app.services.failed_answer import (
    INCOMPLETE_REQUEST,
    UNREADABLE_REQUEST,
)
from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.assistant.direct_reply import DirectReply, corrected
from apps.infra.llm_app.assistant.reply_end import cut_off_event
from apps.infra.llm_app.chat_limits import MAX_CHAT_HTTP_BODY_BYTES
from apps.infra.llm_app.funded_chat.config import (
    PUBLIC_LABEL,
    FundedChatConfigurationError,
)
from apps.infra.llm_app.funded_chat.errors import provider_error_payload
from apps.infra.llm_app.funded_chat.provider import litellm_provider_call
from apps.infra.llm_app.funded_chat.service import FundedChatDenied, FundedChatService
from apps.infra.llm_app.services import UserLLMService
from apps.infra.llm_app.views.chat_destination import (  # noqa: F401 (re-exported)
    for_the_page,
    free_messages_label,
    free_messages_note,
    _chat_destination,
    _destination_changed,
    _destination_unavailable,
    managed_entry,
    managed_listing,
)
from apps.infra.llm_app.views.chat_funded import funded_answer, funded_events
from apps.infra.llm_app.views.chat_managed import (  # noqa: E402,F401 (re-exported)
    CONFIRM_WINDOW_SECONDS,
    _action_context,
    _chat_messages,
    _confirmed_call,
    _managed_answer,
    _managed_turn,
)
from apps.infra.llm_app.views.chat_prompt import (  # noqa: F401 (re-exported)
    _build_system_prompt,
    _derive_app_name,
    _history_messages,
    _inject_project_root,
    _owned_project_slug,
    is_guide,
    request_context,
)
from apps.infra.llm_app.views.speech import api_tts, api_tts_relay  # noqa: F401
from apps.infra.llm_app.views.sse_utils import with_keepalive

#: What a user on the SciTeX-funded allowance sees instead of a provider/model id.
FUNDED_MODEL_LABEL = PUBLIC_LABEL


def _request_idempotency_key(request) -> str:
    value = request.headers.get("Idempotency-Key")
    if value is None:
        return uuid.uuid4().hex
    if value != value.strip() or not 1 <= len(value) <= 200:
        raise ValueError("invalid Idempotency-Key")
    return value


@dataclass(frozen=True)
class FundedAnswer:
    """What the user is shown of a funded answer."""

    text: str
    #: The ``cut_off`` event of an answer that ended at the output limit.
    cut_off: dict | None = None


def _execute_funded_chat(
    user, messages: list[dict], idempotency_key: str, config, destination
) -> FundedAnswer:
    """The sole executor for every no-BYOK provider request."""

    request_body = json.dumps(
        {"messages": messages}, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    ended = threading.Event()
    result = FundedChatService(config=config).execute(
        user,
        idempotency_key=idempotency_key,
        request_body=request_body,
        provider_call=partial(
            litellm_provider_call,
            api_base=destination.api_base,
            on_cut_off=ended.set,
        ),
    )
    # The ledger keeps what the provider sent; a replay is checked again here.
    fix = DirectReply(messages, user).correction(result.text, name_missing=False)
    # The ledger does not say why an answer ended: a replay is judged by its count.
    cut = ended.is_set() or result.completion_tokens >= config.max_tokens
    if fix and fix["type"] == "replace":
        cut = False  # taken back: there is no rest to ask for
    return FundedAnswer(
        corrected(result.text, fix),
        cut_off_event(visible=bool(result.text.strip())) if cut else None,
    )


def _funded_error_payload(exc: FundedChatDenied, *, model: str) -> dict:
    from apps.infra.llm_app.chat_error_cards import error_card

    # A limit of the provider hits all free messages at once; the asker's own
    # count is not the reason and does not go down for it.
    shown = "free_busy" if exc.category == "rate_limit" else exc.category
    card = error_card(shown)
    action = {}
    if shown in ("email_unverified", "quota_reached", "free_busy"):
        # The one thing that unblocks this reader, as a link in the panel.
        action = {
            "action_url": card["action_url"],
            "action_label": str(card["action_label"]),
        }
    return {
        "category": exc.category,
        # One short sentence a reader can act on ("You have used today's free
        # messages"), shown instead of the generic error.
        "message": str(card["title"]),
        **action,
        "remaining": None,
        "reset_at": "",
        "model": model,
        "error": "AI provider request failed",
        "retry_after": exc.retry_after_seconds,
        "support_id": exc.support_id,
    }


def _sanitized_provider_payload(exc: BaseException, *, model: str = "") -> dict:
    """Build the browser contract without retaining provider exception text."""

    return provider_error_payload(
        exc,
        remaining=None,
        reset_at="",
        model=model,
    )


@login_required
@require_http_methods(["GET"])
def api_current_model(request):
    """Return the destination clients must show before submitting a prompt.

    On a managed deployment ``destinations`` lists every destination the user
    may switch to; ``destination`` is the default (the first).
    """
    try:
        destination, funded_config, _ = _chat_destination(UserLLMService(request.user))
    except (ValueError, FundedChatConfigurationError):
        return _destination_unavailable(request.user, status=200)
    detail = {
        "success": True,
        "model": destination.model,
        "destination": for_the_page(destination.as_dict()),
        "funded": funded_config is not None,
    }
    if funded_config is not None:
        detail["note"] = free_messages_note(funded_config.provider)
        detail["destination"]["label"] = free_messages_label(
            funded_config.provider, destination.model
        )
    if destinations.managed_for(request.user):
        detail.update(managed_listing(request.user))
        if health := sdk_chat.configured_health_status(destination):
            detail["health"] = health
    response = JsonResponse(detail)
    response["Cache-Control"] = "no-store"
    return response


def _bad_request(data):
    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        return JsonResponse({"success": False, "error": INCOMPLETE_REQUEST}, status=400)
    return None


def _account_changed(request):
    """Refuse a question from a page another account has signed in over since.

    The page holds the previous user's conversation and would send it along as
    history. It says for whom it was made (account-storage.ts); a request that
    does not say is not refused: access is decided by the session alone.
    """
    from django.utils.translation import gettext as _

    page = request.headers.get("X-Page-Account")
    if page is None or page == str(request.user.pk):
        return None
    error = _(
        "Another account has signed in since this page was opened. Copy your "
        "text, then reload the page."
    )
    return JsonResponse(
        {"success": False, "category": "account_changed", "error": error}, status=409
    )


def _parse_chat_request(request):
    """``(idempotency_key, data, None)`` or ``(None, None, error response)``."""
    changed = _account_changed(request)
    if changed is not None:
        return None, None, changed
    if len(request.body) > MAX_CHAT_HTTP_BODY_BYTES:
        return (
            None,
            None,
            JsonResponse(
                {
                    "success": False,
                    "error": gettext(
                        "This message is too large. Shorten it or attach less."
                    ),
                },
                status=413,
            ),
        )
    try:
        idempotency_key = _request_idempotency_key(request)
    except ValueError:
        return (
            None,
            None,
            JsonResponse(
                {"success": False, "error": "Invalid Idempotency-Key"}, status=400
            ),
        )
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return (
            None,
            None,
            JsonResponse({"success": False, "error": UNREADABLE_REQUEST}, status=400),
        )
    refused = _bad_request(data)
    if refused is not None:
        return None, None, refused
    return idempotency_key, data, None


@transaction.non_atomic_requests
@login_required
@require_http_methods(["POST"])
async def api_chat_stream(request):
    """Streaming AI chat endpoint using Server-Sent Events."""
    import json as _json

    from django.http import StreamingHttpResponse

    from apps.infra.llm_app.services.llm_service import UserLLMService as _ULS

    idempotency_key, data, refused = _parse_chat_request(request)
    if refused is not None:
        return refused

    context = request_context(data)
    # Derive app_name from page context for accurate usage tracking
    app_name = _derive_app_name(context)

    entry = None
    if await sync_to_async(destinations.managed_for)(request.user):
        entry, refused = managed_entry(data.get("destination_id"), request.user)
        if refused is not None:
            return refused
        destination, funded_config, use_connection = entry.destination, None, False
        service = None
    else:
        service = await sync_to_async(_ULS)(user=request.user)
        try:
            destination, funded_config, use_connection = _chat_destination(service)
        except (ValueError, FundedChatConfigurationError):
            return _destination_unavailable(request.user)
        if not destination.matches(data.get("destination_id")):
            return _destination_changed()
    use_funded = funded_config is not None
    if entry is not None:
        managed_events = await _managed_turn(request, data, entry)
    elif use_funded:
        ask = partial(_execute_funded_chat, request.user)
        free_events = funded_events(
            request, data, idempotency_key, funded_config, destination, ask
        )
    else:
        messages = await _chat_messages(data, request.user, can_act=use_connection)

    # Resolve project root for media detection in tool results
    username = request.user.username
    project_slug = _owned_project_slug(context.get("project_slug"), username)
    project_root_str = None
    project_found = False
    if project_slug:
        try:
            from apps.infra.project_app.models import Project
            from apps.infra.project_app.services.filesystem.paths import (
                get_project_root_path,
            )

            project = await sync_to_async(
                lambda: Project.objects.filter(
                    owner=request.user, slug=project_slug
                ).first()
            )()
            if project:
                project_found = True
                root = await sync_to_async(get_project_root_path)(request.user, project)
                if root:
                    project_root_str = str(root)
        except Exception:
            pass

    async def sse_generator():
        # Emit project context so frontend can build blob URLs for media
        if project_found:
            yield (
                f"data: {_json.dumps({'type': 'context', 'username': username, 'slug': project_slug})}\n\n"
            )
        try:
            if use_funded:
                async with aclosing(with_keepalive(free_events)) as stream:
                    async for event in stream:
                        yield event
            elif entry is not None:
                async with aclosing(with_keepalive(managed_events)) as stream:
                    async for event in stream:
                        yield event
            else:
                async for event in with_keepalive(
                    service.complete_with_tools_streaming(
                        messages=messages,
                        app_name=app_name,
                        feature="ai_chat_stream",
                        project_root=project_root_str,
                        model=destination.model,
                        api_base=destination.api_base,
                        request=request,
                    )
                ):
                    yield event
        except FundedChatDenied as exc:
            payload = {
                "type": "error",
                **_funded_error_payload(exc, model=destination.model),
            }
            yield f"data: {_json.dumps(payload)}\n\n"
        except Exception as exc:
            payload = {
                "type": "error",
                **_sanitized_provider_payload(exc, model=destination.model),
            }
            yield f"data: {_json.dumps(payload)}\n\n"
        yield "data: [DONE]\n\n"

    response = StreamingHttpResponse(sse_generator(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


@transaction.non_atomic_requests
@login_required
@require_http_methods(["POST"])
async def api_chat(request):
    """Non-streaming AI chat endpoint with MCP tool access."""
    from apps.infra.llm_app.services.llm_service import LLMProviderError, RateLimitError

    idempotency_key, data, refused = _parse_chat_request(request)
    if refused is not None:
        return refused

    app_name = _derive_app_name(request_context(data))

    if await sync_to_async(destinations.managed_for)(request.user):
        entry, refused = managed_entry(data.get("destination_id"), request.user)
        if refused is not None:
            return refused
        return await _managed_answer(request, data, entry)

    service = await sync_to_async(UserLLMService)(user=request.user)
    try:
        destination, funded_config, use_connection = _chat_destination(service)
    except (ValueError, FundedChatConfigurationError):
        return _destination_unavailable(request.user)
    if not destination.matches(data.get("destination_id")):
        return _destination_changed()

    if funded_config is not None:
        try:
            import time

            t0 = time.monotonic()
            ask = partial(_execute_funded_chat, request.user)
            result = await funded_answer(
                request, data, idempotency_key, funded_config, destination, ask
            )
            elapsed = int((time.monotonic() - t0) * 1000)
            return JsonResponse(
                {
                    "success": True,
                    "text": result["text"],
                    "cut_off": result["cut_off"],
                    "tools_used": result["tools_used"],
                    "response_time_ms": elapsed,
                    "funded": True,
                }
            )
        except FundedChatDenied as exc:
            payload = _funded_error_payload(exc, model=FUNDED_MODEL_LABEL)
            status = (
                429
                if exc.category in {"quota_reached", "rate_limit"}
                else 403
                if exc.category == "email_unverified"
                else 502
            )
            return JsonResponse({"success": False, **payload}, status=status)
        except Exception as exc:
            payload = _sanitized_provider_payload(exc, model=FUNDED_MODEL_LABEL)
            return JsonResponse({"success": False, **payload}, status=502)

    messages = await _chat_messages(data, request.user, can_act=use_connection)
    try:
        result = await service.complete_with_tools(
            messages=messages,
            app_name=app_name,
            feature="ai_chat",
            model=destination.model,
            api_base=destination.api_base,
            request=request,
        )
        return JsonResponse(
            {
                "success": True,
                "text": result["text"],
                "cut_off": result["cut_off"],
                "tools_used": result["tools_used"],
                "response_time_ms": result["response_time_ms"],
            }
        )

    except RateLimitError as exc:
        payload = _sanitized_provider_payload(exc, model=destination.model)
        return JsonResponse({"success": False, **payload}, status=429)
    except LLMProviderError as exc:
        payload = _sanitized_provider_payload(exc, model=destination.model)
        return JsonResponse({"success": False, **payload}, status=502)
    except Exception as exc:
        payload = _sanitized_provider_payload(exc, model=destination.model)
        return JsonResponse({"success": False, **payload}, status=502)
