import asyncio
import json
import uuid
from functools import partial

from asgiref.sync import sync_to_async

from channels.layers import get_channel_layer
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_http_methods
from scitex_sdk.app import chat as sdk_chat

from apps.infra.llm_app.funded_chat.config import (
    PUBLIC_LABEL,
    FundedChatConfigurationError,
    load_funded_chat_config,
)
from apps.infra.llm_app.funded_chat.errors import provider_error_payload
from apps.infra.llm_app.funded_chat.provider import litellm_provider_call
from apps.infra.llm_app.funded_chat.service import FundedChatDenied, FundedChatService
from apps.infra.llm_app.services import UserLLMService
from apps.infra.llm_app.views.chat_prompt import (  # noqa: F401 (re-exported)
    _build_system_prompt,
    _derive_app_name,
    _history_messages,
    _inject_project_root,
    _owned_project_slug,
    is_guide,
    request_context,
)
from apps.infra.llm_app.views.sse_utils import build_multimodal_user_msg, with_keepalive

MAX_CHAT_HTTP_BODY_BYTES = 131_072
#: What a user on the SciTeX-funded allowance sees instead of a provider/model id.
FUNDED_MODEL_LABEL = PUBLIC_LABEL


async def _chat_messages(data: dict, user, *, can_act: bool) -> list[dict]:
    """System text, the prior turns, then the new message; the size is logged."""
    from apps.infra.llm_app.page_context import log_system_text

    context = request_context(data)
    # sync_to_async: the SERI panel prompt reads the project from the DB.
    system_prompt = await sync_to_async(_build_system_prompt)(
        context, user, can_act=can_act
    )
    if can_act:
        system_prompt = await _inject_project_root(
            system_prompt, user, context.get("project_slug", "")
        )
    log_system_text(system_prompt, mode="guide" if is_guide(context) else "full")
    return [
        {"role": "system", "content": system_prompt},
        *_history_messages(data.get("history")),
        build_multimodal_user_msg(
            data.get("prompt", "").strip(), data.get("attachments", [])
        ),
    ]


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


def _chat_destination(service):
    """Bind the advertised destination to the provider snapshot used for dispatch."""
    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED:
        return sdk_chat.configured_destination(), None, False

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


async def _managed_assistant_events(destination, messages):
    """Bridge the SDK's provider iterator without blocking the Hub event loop."""
    events = sdk_chat.stream_chat(
        messages[-1]["content"],
        system_prompt=messages[0]["content"],
        history=messages[1:-1],
        max_history=len(messages),
        destination=destination,
    )
    pending = None
    try:
        while True:
            pending = asyncio.create_task(asyncio.to_thread(next, events, None))
            event = await asyncio.shield(pending)
            pending = None
            if event is None:
                break
            yield event
    finally:
        if pending is None:
            events.close()
        else:
            # A disconnected browser must not close a generator mid-read.
            pending.add_done_callback(lambda _task: events.close())


def _destination_unavailable(*, status: int = 503):
    detail = {"success": False, "error": "No approved AI destination is configured."}
    if settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED:
        detail["error"] = "The workspace AI destination is unavailable. Contact your administrator."
        if planned := sdk_chat.planned_destination():
            detail["planned_destination"] = planned
    else:
        detail["settings_url"] = "/accounts/settings/ai-providers/"
    response = JsonResponse(detail, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _destination_changed():
    return JsonResponse(
        {"success": False, "error": "AI destination changed. Review it before sending again."},
        status=409,
    )


@login_required
@require_http_methods(["GET"])
def api_current_model(request):
    """Return the destination clients must show before submitting a prompt."""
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
        if health := sdk_chat.configured_health_status(destination):
            detail["health"] = health
    response = JsonResponse(detail)
    response["Cache-Control"] = "no-store"
    return response


@login_required
@require_http_methods(["POST"])
def api_tts(request):
    """Read chat text using the Hub server's offline speech engine."""
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    if not isinstance(data, dict) or not isinstance(data.get("text"), str):
        return JsonResponse({"error": "text required"}, status=400)
    text = data["text"].strip()[:4096]
    voice = data.get("voice")
    if not text or (voice is not None and not isinstance(voice, str)):
        return JsonResponse({"error": "Invalid speech request"}, status=400)
    if data.get("backend") not in (None, "", "pyttsx3"):
        return JsonResponse({"error": "Only offline server speech is available."}, status=400)

    try:
        from scitex_audio import generate_bytes

        audio = generate_bytes(text, backend="pyttsx3", voice=voice)
    except (ImportError, OSError, RuntimeError, ValueError):
        return JsonResponse({"error": "Offline server speech is unavailable."}, status=503)
    if not audio:
        return JsonResponse({"error": "Offline server speech is unavailable."}, status=503)
    content_type = "audio/wav" if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE" else "audio/mpeg"
    return HttpResponse(audio, content_type=content_type, headers={"Cache-Control": "no-store"})


@login_required
@require_http_methods(["POST"])
def api_tts_relay(request):
    """Relay TTS from container agent to user's browser via channel layer.

    Called by scitex MCP ``audio_speak`` inside Apptainer when it detects
    it's running in a container context (SCITEX_CONTAINER=1).  Pushes a
    ``tts_speak`` message to the user's terminal WebSocket group so the
    browser can call ``/llm/api/tts/`` and play audio through speakers.
    """
    import logging

    logger = logging.getLogger(__name__)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    text = data.get("text", "").strip()[:4096]
    if not text:
        return JsonResponse({"error": "text required"}, status=400)

    username = request.user.username
    group_name = f"speech_{username}"

    try:
        from asgiref.sync import async_to_sync

        channel_layer = get_channel_layer()
        # Use async_to_sync (not a throwaway new_event_loop) so the send runs
        # on the same event loop the in-memory/Redis channel layer is bound to.
        # InMemoryChannelLayer keys its queues to the running loop, so sending
        # on an isolated loop would silently drop the message for any reader on
        # the request's loop.
        async_to_sync(channel_layer.group_send)(
            group_name,
            {"type": "tts_speak", "text": text},
        )
        return JsonResponse({"success": True, "relayed_to": group_name})
    except Exception as e:
        logger.error("TTS relay failed: %s", e)
        return JsonResponse({"error": str(e)}, status=500)


@transaction.non_atomic_requests
@login_required
@require_http_methods(["POST"])
async def api_chat_stream(request):
    """Streaming AI chat endpoint using Server-Sent Events."""
    import json as _json

    from django.http import StreamingHttpResponse

    from apps.infra.llm_app.services.llm_service import UserLLMService as _ULS

    if len(request.body) > MAX_CHAT_HTTP_BODY_BYTES:
        return JsonResponse(
            {"success": False, "error": "Request too large"}, status=413
        )
    try:
        idempotency_key = _request_idempotency_key(request)
    except ValueError:
        return JsonResponse(
            {"success": False, "error": "Invalid Idempotency-Key"}, status=400
        )
    try:
        data = _json.loads(request.body)
    except _json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON"}, status=400)

    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        return JsonResponse(
            {"success": False, "error": "prompt is required"}, status=400
        )

    context = request_context(data)
    # Derive app_name from page context for accurate usage tracking
    app_name = _derive_app_name(context)

    service = await sync_to_async(_ULS)(user=request.user)
    try:
        destination, funded_config, use_connection = _chat_destination(service)
    except (ValueError, FundedChatConfigurationError):
        return _destination_unavailable()
    if not destination.matches(data.get("destination_id")):
        return _destination_changed()
    use_funded = funded_config is not None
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
            elif not use_connection:
                async for event in with_keepalive(
                    _managed_assistant_events(destination, messages)
                ):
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

    if len(request.body) > MAX_CHAT_HTTP_BODY_BYTES:
        return JsonResponse(
            {"success": False, "error": "Request too large"}, status=413
        )
    try:
        idempotency_key = _request_idempotency_key(request)
    except ValueError:
        return JsonResponse(
            {"success": False, "error": "Invalid Idempotency-Key"}, status=400
        )
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON"}, status=400)

    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        return JsonResponse(
            {"success": False, "error": "prompt is required"}, status=400
        )

    app_name = _derive_app_name(request_context(data))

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

    if not use_connection:
        chunks = []
        async for event in _managed_assistant_events(destination, messages):
            if event["type"] == "error":
                return JsonResponse({"success": False, "error": event["error"]}, status=502)
            if event["type"] == "chunk":
                chunks.append(event["text"])
        return JsonResponse({"success": True, "text": "".join(chunks), "tools_used": []})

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
