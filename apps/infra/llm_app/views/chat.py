import json
import uuid
from functools import partial

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from scitex_sdk.app import chat as sdk_chat

from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    actions_for,
    resolve_project,
)
from apps.infra.llm_app.assistant.turn import (
    actions_prompt,
    assistant_events,
    identity_line,
)
from apps.infra.llm_app.funded_chat.config import (
    PUBLIC_LABEL,
    FundedChatConfigurationError,
)
from apps.infra.llm_app.funded_chat.errors import provider_error_payload
from apps.infra.llm_app.funded_chat.provider import litellm_provider_call
from apps.infra.llm_app.funded_chat.service import FundedChatDenied, FundedChatService
from apps.infra.llm_app.services import UserLLMService
from apps.infra.llm_app.views.chat_destination import (  # noqa: F401 (re-exported)
    _chat_destination,
    _destination_changed,
    _destination_unavailable,
    managed_entry,
    managed_listing,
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
from apps.infra.llm_app.views.sse_utils import build_multimodal_user_msg, with_keepalive

MAX_CHAT_HTTP_BODY_BYTES = 131_072
#: What a user on the SciTeX-funded allowance sees instead of a provider/model id.
FUNDED_MODEL_LABEL = PUBLIC_LABEL


async def _chat_messages(
    data: dict, user, *, can_act: bool, entry=None, actions=()
) -> list[dict]:
    """System text, the prior turns, then the new message; the size is logged.

    On a managed destination (``entry``) the text starts with who the
    assistant is (that destination) and ends with the app actions it may run.
    """
    from apps.infra.llm_app.page_context import log_system_text

    context = request_context(data)
    # Off the event loop: an app's page context may read the database.
    system_prompt = await sync_to_async(_build_system_prompt)(
        context, user, can_act=can_act or bool(actions)
    )
    if can_act:
        system_prompt = await _inject_project_root(
            system_prompt, user, context.get("project_slug", "")
        )
    if entry is not None:
        system_prompt = "\n\n".join(
            part
            for part in (identity_line(entry), system_prompt, actions_prompt(actions))
            if part
        )
    log_system_text(system_prompt, mode="guide" if is_guide(context) else "full")
    return [
        {"role": "system", "content": system_prompt},
        *_history_messages(data.get("history")),
        build_multimodal_user_msg(
            data.get("prompt", "").strip(), data.get("attachments", [])
        ),
    ]


def _action_context(request, context: dict) -> ActionContext:
    """The asking user, their selected project (owned only) and the page."""
    from urllib.parse import parse_qs, urlsplit

    page = context.get("ctx_path") or context.get("page") or ""
    page = page if isinstance(page, str) else ""
    ref = context.get("project_slug")
    if not ref and page:
        ref = (parse_qs(urlsplit(page).query).get("project") or [""])[0]
    project = resolve_project(request.user, ref) if ref else None
    return ActionContext(request=request, user=request.user, project=project, page=page)


#: How long a destructive call waits for the user's Confirm in the pane.
CONFIRM_WINDOW_SECONDS = 600


def _confirmed_call(ctx: ActionContext, token: object, actions: list):
    """The destructive call this user confirms with ``token``; runs at most once.

    Only a call stored for the same user and project within the window, whose
    action is still offered on this page, is returned.
    """
    from datetime import timedelta

    from django.utils import timezone

    from apps.infra.llm_app.models import AssistantStep

    if not isinstance(token, str) or not 16 <= len(token) <= 64:
        return None
    step = AssistantStep.objects.filter(
        user=ctx.user,
        confirm_token=token,
        status="needs_confirmation",
        project_ref=ctx.project_ref,
        created_at__gte=timezone.now() - timedelta(seconds=CONFIRM_WINDOW_SECONDS),
    ).first()
    action = next((a for a in actions if step and a.name == step.name), None)
    if action is None:
        return None
    claimed = AssistantStep.objects.filter(
        pk=step.pk, status="needs_confirmation"
    ).update(status="confirmed")
    return (action, step.arguments) if claimed else None


async def _managed_turn(request, data: dict, entry):
    """Messages and events of one managed-assistant turn (actions included)."""
    ctx = await sync_to_async(_action_context)(request, request_context(data))
    actions = await sync_to_async(actions_for)(ctx) if entry.tools else []
    confirmed = None
    if actions and data.get("confirm_token"):
        confirmed = await sync_to_async(_confirmed_call)(
            ctx, data.get("confirm_token"), actions
        )
    messages = await _chat_messages(
        data, request.user, can_act=False, entry=entry, actions=actions
    )
    return assistant_events(
        entry, messages, ctx=ctx, actions=actions, confirmed=confirmed
    )


def _request_idempotency_key(request) -> str:
    value = request.headers.get("Idempotency-Key")
    if value is None:
        return uuid.uuid4().hex
    if value != value.strip() or not 1 <= len(value) <= 200:
        raise ValueError("invalid Idempotency-Key")
    return value


def _execute_funded_chat(
    user, messages: list[dict], idempotency_key: str, config, destination
):
    """The sole executor for every no-BYOK provider request."""

    request_body = json.dumps(
        {"messages": messages}, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return FundedChatService(config=config).execute(
        user,
        idempotency_key=idempotency_key,
        request_body=request_body,
        provider_call=partial(litellm_provider_call, api_base=destination.api_base),
    )


def _funded_error_payload(exc: FundedChatDenied, *, model: str) -> dict:
    from apps.infra.llm_app.chat_error_cards import error_card

    card = error_card(exc.category)
    action = {}
    if exc.category == "email_unverified":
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
        return _destination_unavailable(status=200)
    detail = {
        "success": True,
        "model": destination.model,
        "destination": destination.as_dict(),
        "funded": funded_config is not None,
    }
    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED:
        detail.update(managed_listing())
        if health := sdk_chat.configured_health_status(destination):
            detail["health"] = health
    response = JsonResponse(detail)
    response["Cache-Control"] = "no-store"
    return response


def _bad_request(data):
    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        return JsonResponse(
            {"success": False, "error": "prompt is required"}, status=400
        )
    return None


def _parse_chat_request(request):
    """``(idempotency_key, data, None)`` or ``(None, None, error response)``."""
    if len(request.body) > MAX_CHAT_HTTP_BODY_BYTES:
        return (
            None,
            None,
            JsonResponse({"success": False, "error": "Request too large"}, status=413),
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
            JsonResponse({"success": False, "error": "Invalid JSON"}, status=400),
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
    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED:
        entry, refused = managed_entry(data.get("destination_id"))
        if refused is not None:
            return refused
        destination, funded_config, use_connection = entry.destination, None, False
        service = None
    else:
        service = await sync_to_async(_ULS)(user=request.user)
        try:
            destination, funded_config, use_connection = _chat_destination(service)
        except (ValueError, FundedChatConfigurationError):
            return _destination_unavailable()
        if not destination.matches(data.get("destination_id")):
            return _destination_changed()
    use_funded = funded_config is not None
    if entry is not None:
        managed_events = await _managed_turn(request, data, entry)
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
                result = await sync_to_async(
                    _execute_funded_chat, thread_sensitive=True
                )(request.user, messages, idempotency_key, funded_config, destination)
                yield f"data: {_json.dumps({'type': 'chunk', 'text': result.text})}\n\n"
            elif entry is not None:
                async for event in with_keepalive(managed_events):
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


async def _managed_answer(request, data: dict, entry) -> JsonResponse:
    """The non-streamed managed turn: the text, the actions run, pages opened."""
    chunks, tools_used, opened, steps, confirmations = [], [], [], [], []
    async for event in await _managed_turn(request, data, entry):
        if event["type"] == "error":
            return JsonResponse({"success": False, "error": event["error"]}, status=502)
        if event["type"] == "chunk":
            chunks.append(event["text"])
        elif event["type"] == "tool_start":
            tools_used.append(event["name"])
        elif event["type"] == "tool_end":
            steps.append({k: v for k, v in event.items() if k != "type"})
        elif event["type"] == "confirm":
            confirmations.append({k: v for k, v in event.items() if k != "type"})
        elif event["type"] == "open":
            opened.append({"url": event["url"], "label": event["label"]})
    return JsonResponse(
        {
            "success": True,
            "text": "".join(chunks),
            "tools_used": tools_used,
            "steps": steps,
            "confirmations": confirmations,
            "opened": opened,
        }
    )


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

    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED:
        entry, refused = managed_entry(data.get("destination_id"))
        if refused is not None:
            return refused
        return await _managed_answer(request, data, entry)

    service = await sync_to_async(UserLLMService)(user=request.user)
    try:
        destination, funded_config, use_connection = _chat_destination(service)
    except (ValueError, FundedChatConfigurationError):
        return _destination_unavailable()
    if not destination.matches(data.get("destination_id")):
        return _destination_changed()

    messages = await _chat_messages(data, request.user, can_act=use_connection)
    if funded_config is not None:
        try:
            import time

            t0 = time.monotonic()
            result = await sync_to_async(_execute_funded_chat, thread_sensitive=True)(
                request.user, messages, idempotency_key, funded_config, destination
            )
            elapsed = int((time.monotonic() - t0) * 1000)
            return JsonResponse(
                {
                    "success": True,
                    "text": result.text,
                    "tools_used": [],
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
